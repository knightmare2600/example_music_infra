# Example Music Limited — Beginner's Guide to Ansible

> **Classification:** Internal — Infrastructure
> **Forest:** `jukebox.internal`
> **Domains:** `example.net` · `example.org` · `example.com`
> **Provisioning network:** `192.168.139.0/24`
> **Credentials:** See password manager — do **not** store passwords in this document

---

## Purpose

This document provides a practical introduction to Ansible as it is actually used at
Example Music. It started as a write-up of one real troubleshooting/learning session on
`EXADNSVRK001` (the sudo/become/reboot walkthrough further down still uses that session's
real captured output — new administrators are encouraged to compare their own output
against it). It has since grown to cover the repository's actual architecture: how the
inventory is organised, where `group_vars`/`host_vars` have to live and why, how a
brand-new host gets correct variables before it's even in the inventory file, and what
"idempotent" means in practice rather than just in the textbook definition.

If you only read one thing before touching this repo, read
**[Inventory and group_vars — the part that isn't optional](#inventory-and-group_vars--the-part-that-isnt-optional)**.
It explains a mistake that is easy to make, silent when made, and was made once already
in this repo's own history.

---

## What is Ansible?

Ansible is an automation framework used to configure, deploy and maintain systems.

Rather than manually logging into servers and performing repetitive administrative tasks, administrators write **playbooks** which describe the desired state of a system.

Typical uses include:

- Installing software
- Managing users
- Deploying configuration files
- Managing DNS
- Restarting services
- Provisioning infrastructure

At Example Music, Ansible is used as the primary Linux configuration and deployment platform, and (via `windows_bootstrap`/`windows_dc`/`windows_adschema`) the primary Windows one too.

---

## Example Environment

The following examples were captured from:

```text
Hostname : EXADNSVRK001
Address  : 192.168.139.8
Role     : DNS Server
Domain   : jukebox.internal
```

---

## How This Repository Is Organised

Everything Ansible needs to run — inventory, generated group variables, and (for the
Windows AD demo data) pre-generated JSON — is produced from a small set of hand-maintained
files in **`benarbejde/`** (Danish: roughly "the legwork done in advance"), at the repo
root, outside `ansible/` entirely:

| File | What it is |
|------|------------|
| `sites.csv` | One row per site — subnet, gateway, city, country, entity, timezone |
| `devices.csv` | **Exceptions only** — a device row is only needed if it doesn't fit the standard addressing convention |
| `address_policy.csv` | The standard addressing convention (which host-role gets which octet offset) as data |
| `begyndelse.json` | Well-known service addresses (DNS, Ansible control node, PBX, Rudder…) for consumers that run *before* Ansible exists on a box (`bindme.sh`, `ansibleme.sh`) |
| `ad_forest.json` | AD forest identity — domain FQDN, NetBIOS name, DNS forwarders — single source for what used to be three separately hardcoded variables. `domain_fqdn` is genuinely changeable — every consumer derives from it rather than hardcoding `jukebox.internal` — one edit here (e.g. to an illustrative `disco.internal`, not a real value) is all a rename would take, no other file should need touching |
| `generate_inventory.py` | Reads all of the above, writes `ansible/configs/inventory/*.ini` (one file per site) plus `group_vars/all/site_services.yml` |

The rule that makes this work: **nothing downstream hardcodes a fact that one of these
files already states.** If you need to know a site's subnet, a device's IP, or the AD
domain name, there is exactly one file that says so, and every consumer — Ansible
playbooks, the pre-Ansible bootstrap shell scripts, `bind9-dns.yml`'s DNS zone generation —
reads the same one. `.githooks/pre-commit` auto-copies the subset of `benarbejde/` that the
PXE preseed web server needs into `bootstrap/web/proxmox/` on every commit, so that copy can
never drift from the source of truth by hand-editing.

### Two separate deploy mechanisms — don't conflate them

`benarbejde/` files reach two genuinely different audiences, via two genuinely different,
unrelated mechanisms. Mixing them up is an easy, recurring source of confusion:

1. **`.githooks/pre-commit` → `bootstrap/web/proxmox/`.** Feeds the PXE/preseed web server —
   consumers that run *before* Ansible (or even a git clone) exists on a box at all
   (`bindme.sh`, early preseed/unattend stages). Fires automatically on every commit.
2. **`ansible/playbooks/linux/tools.yml` → `/etc/example-music/` on every Ansible-managed
   Linux host.** Feeds consumers that are themselves Ansible plays — `sites.csv`,
   `devices.csv`, `address_policy.csv`, `ad_forest.json`, and the TDF-derived `ad_*.json`
   files all go here identically, via the same `copy:` task pattern in the same playbook.
   This is a normal Ansible run, not automatic — it needs to have actually been run (or
   re-run) against a given host for that host's `/etc/example-music/` copy to be current.
   The **Ansible control node counts as one of these hosts** — it doesn't get a free pass
   just because it also happens to hold the git clone `benarbejde/` itself came from.

**Why not just have Ansible read `benarbejde/` directly, skipping the `/etc/example-music/`
copy entirely?** Two files in the whole repo do exactly this (`linux/tools.yml` itself, and
`proxmox/bootstrap-new-node.yml`, via a `{{ playbook_dir }}/../../../benarbejde/...}}`
relative path) — and it works fine for them, *because* each is one standalone playbook
sitting at one fixed, known directory depth. It does **not** generalise to `group_vars/`
files like `group_vars/all/vars.yml`, which get auto-loaded for every play across the whole
tree regardless of depth (`windows_dc/playbooks/`, `bind9/`, `rudder/`,
`windows_bootstrap/playbooks/`, …) — a single relative-path expression can't correctly
count `../` for all of them at once. `/etc/example-music/` is a fixed, depth-independent
path that works the same way from anywhere, which is exactly why `group_vars/all/vars.yml`'s
`ad_forest_json_path` and `bind9-dns.yml`'s own copy of the same pattern both hardcode it
rather than deriving it. (One thing that *isn't* the reason: on a real control node built via
`ansibleme.sh`, the working `ansible/` directory is actually a symlink to the real git clone
— confirmed empirically that this doesn't break `{{ playbook_dir }}`-relative resolution,
Ansible resolves the real path transparently. The symlink is a non-issue either way.)

### A worked example: `people.csv`/`devices.csv` + their merge scripts

`benarbejde/people.csv`/`groups.csv`/`devices.csv` and their respective
`merge_ad_users.py`/`merge_ad_computers.py` scripts are worth knowing about specifically
because they show where the "single source of truth" boundary is drawn. Each CSV is
hand-authored data (people/bands, real per-site equipment); each script is a hand-run,
offline tool that turns its CSV into `ad_users.json`/`ad_groups.json`/`ad_computers.json`.
**No playbook or task reads either CSV or invokes either script, at any point.** Only the
JSON they produce — deployed to `/etc/example-music/` — is a real Ansible dependency
(read by `windows_adschema/playbooks/{20,30,40}-*.yml`). This is deliberate: a change to
either CSV's format can never silently break a live playbook run, because nothing live
ever touches the CSV directly.

(This replaced an older pairing, `benarbejde/jukebox.example.tdf` + `parse_tdf.py` — a
legacy PowerShell-literal format retired 2026-10-18 and archived at
`benarbejde/archive/`, once its own data had been confirmed re-derivable losslessly from
the already-correct, already-live `ad_users.json`/`ad_groups.json`. Same boundary,
same lesson — only the concrete tool names changed.)

**Correct invocation to actually redeploy a `benarbejde/` fix to the control node itself**,
confirmed live 2026-09-23 fixing a bad `ad_users.json` record:

```
ansible@EXAANSFRD001[~/ansible]$ git pull
ansible@EXAANSFRD001[~/ansible]$ ansible-playbook playbooks/linux/tools.yml -i configs/inventory --limit EXAANSFRD001 --ask-vault-pass
```

`--limit EXAANSFRD001` targets just the control node — the file you edited only needs to
reach the one host that's about to read it from `/etc/example-music/`, not the whole fleet.
**The `git pull` first is not optional** — `tools.yml`'s "Deploy `ad_users.json` to
`/etc/example-music`" task copies from the *local git checkout* at `~/ansible/benarbejde/`,
not from GitHub directly. Skip the pull and the task copies whatever was already
checked out, which — if that happens to already match what's currently deployed — reports
**`no change`**, exactly as if the fix had already been applied. That "no change" on the one
task you actually care about, right after editing that exact file, is the tell that the pull
was missed, not confirmation the fix landed. Re-run `tools.yml` after pulling — the deploy
task should then show a real change — before re-running whatever playbook actually consumes
the fixed file.

---

## Inventory and `group_vars` — the part that isn't optional

If you've used Puppet, you might look for Ansible's equivalent of `modules.pp` — a config
file that tells the tool "here's where to look for things." Ansible doesn't have a separate
one. **The inventory path you pass with `-i` *is* the search path.**

Specifically: `group_vars/` and `host_vars/` are auto-loaded by a built-in vars plugin
(`ansible.builtin.host_group_vars`). That plugin's own documentation says it "only applies
to inventory sources that are existing paths" — in practice this means `group_vars/` and
`host_vars/` are only discovered when they live **inside** the directory you actually pass
to `-i` (or that `ansible.cfg`'s `inventory =` points at). A directory sitting next to it —
even one directory up, even with an identical name — is not searched. There's no separate
"add this to the search path" setting to reach for; moving the inventory *is* the only lever.

This repo learned that the hard way. `group_vars/` used to sit at `ansible/group_vars/`,
sibling to `ansible/configs/inventory/` (the real, loaded inventory path). It looked correct
— same repo, one directory over — but it silently never applied to a single numbered
playbook, because it was never *inside* the loaded path. The result was a set of
`undefined variable` crashes deep into the `windows_dc` chain that only reproduced on a
fresh host, because a host that had already picked up variables from an earlier working
run kept them cached in its facts. Confirming this took an isolated test harness (a
throwaway inventory + a marker `group_vars/testgroup/vars.yml` file, moved between a
sibling location and a nested one, with `ansible-playbook -i <path> --limit testgroup`
run after each move) rather than reading documentation and guessing — the plugin's actual
behaviour was the only thing that settled it. This is a general lesson worth keeping,
not just an anecdote: when infrastructure behaviour is surprising, build the smallest
possible reproduction before proposing a fix.

The fix was to physically move the directory: `group_vars/` and `host_vars/` now live at
`ansible/configs/inventory/group_vars/` and `.../host_vars/` — genuinely inside the
`inventory =` target. **A symlink was tried first and explicitly rejected**, because this
repo is cloned on Windows, Linux, and macOS, and symlinks don't survive that reliably
(Windows needs special permissions to create them at all; git on Windows can check one out
as a plain text file containing the link target unless `core.symlinks=true` is set, which
isn't guaranteed on every clone). A real directory move, tracked by git like any other file,
works identically everywhere. See `ansible/README.md`'s "`group_vars`/`host_vars` location"
section for the full technical detail — this is deliberately not duplicated here beyond what
a beginner needs to know: **if `ansible.cfg`'s `inventory =` path ever changes, `group_vars`/
`host_vars` have to move with it, or every group-specific variable silently stops applying.**

### What `configs/inventory/` actually contains

```text
configs/inventory/
├── main.ini              ← pvenodes, ansiblehosts, dcs, firewalls (from discovery)
├── rudder.ini             ← Rudder server + relay hosts
├── cld.ini, fal.ini, …    ← one file per site (53 total), generated — do not hand-edit
├── group_vars/
│   ├── all/                ← every host (packages, colours, AD forest identity)
│   ├── linux/               ← Linux-only: privilege escalation
│   ├── windows_nodes/        ← every Windows host: SSH connection settings
│   ├── windows_dc/            ← Domain Controllers
│   └── …
└── host_vars/
    └── <hostname>.yml     ← rare, host-specific overrides
```

Ansible merges every `.ini` file in `configs/inventory/` automatically — you don't list them
individually. Regenerate the generated `.ini` files after changing `sites.csv`/`devices.csv`:

```bash
python3 benarbejde/generate_inventory.py benarbejde/sites.csv \
  -o ansible/configs/inventory --devices benarbejde/devices.csv
```

### When `-i configs/inventory` fails to parse at all

Real incident, 2026-09-19, `EXAANSFRD001`: `ansible-inventory --list -i configs/inventory`
returned `[WARNING]: Unable to parse ... as an inventory source` and an empty result — no
hosts, no groups, nothing. Every individual `.ini` file, pointed at directly
(`-i configs/inventory/frd.ini`), parsed perfectly. This looked exactly like the
`group_vars`/`host_vars`-must-live-inside-the-loaded-path trap above, but it wasn't — this
box's `group_vars`/`host_vars` genuinely already lived in the right place.

**How this was actually root-caused, not guessed:** copying subsets of the real `.ini` files
into a scratch directory and narrowing down which subset still failed (a technique called
delta-debugging) found that a *single* file, alone in an otherwise-empty directory, still
reproduced the exact same failure. That result rules out any theory about *combining*
files — a bad interaction between two files, a duplicate group definition, `main.ini`'s
content, anything cross-file. If one file alone in a directory fails the same way the whole
directory does, the directory-scanning step itself is rejecting the file before any parsing
plugin even sees its content.

That pointed at one specific, checkable thing: `ansible-core`'s directory-based inventory
loader skips files matching a configurable ignore list before handing anything to a parser
plugin. Checking it directly settled it:

```bash
ansible-config dump 2>&1 | grep -i INVENTORY_IGNORE_EXTS
# INVENTORY_IGNORE_EXTS(default) = ('.pyc', '.pyo', '.swp', '.bak', '~', '.rpm', '.md',
#                                    '.txt', '.rst', '.orig', '.ini', '.cfg', '.retry')
```

`.ini` is in that list, on this build's default. Every file in `configs/inventory/` is
named `*.ini` — pointing `-i` at the *directory* silently skipped every single one, leaving
nothing to parse. Pointing `-i` at one specific file bypasses directory scanning entirely,
which is exactly why single-file invocations never showed the problem and looked
inconsistent with the directory failing. Confirmed version-dependent, not universal:
reproduces on `ansible-core` 2.14.18 and 2.17.14, does not reproduce on 2.19.4 — a different
default, not a difference in this repo's data.

**Fixed** in the tracked `ansible/ansible.cfg` by pinning the list explicitly, with `.ini`/
`.cfg` removed:

```ini
inventory_ignore_extensions = .pyc, .pyo, .swp, .bak, ~, .rpm, .md, .txt, .rst, .orig, .retry
```

**Practical takeaway:** `ansible-config dump` (optionally `--only-changed` to see only
settings that differ from ansible-core's own built-in default) shows you what's actually in
effect, not what you assume is in effect from reading `ansible.cfg` alone — a setting can be
silently coming from `ansible-core`'s own defaults, and those defaults are not guaranteed
identical across versions. If a directory-based `-i` mysteriously returns nothing and every
individual file parses fine alone, check the ignore-extensions list before suspecting the
file contents.

### A second, live example of the bare-IP inventory_hostname trap

The ["hostname must be the first token"](#inventory-and-group_vars--the-part-that-isnt-optional)
rule above has bitten this repo twice, not once. `main.ini`'s `[ansiblehosts]` group
(every Ansible control node in the estate — see the table above) was written as
`192.168.69.9    # EXAANSCLD001` — a bare IP with the real hostname only in a trailing
comment. `inventory_hostname` for that line was the literal string `192.168.69.9`, never
`EXAANSCLD001`, because Ansible has no idea a `#`-comment carries any meaning at all — so
`--limit EXAANSCLD001` could never have matched it, and neither would
`host_vars/EXAANSCLD001/`.

The fix wasn't just reformatting that one line — it was noticing that this data already had
a real source of truth elsewhere, and using it instead of maintaining a second, hand-written
copy. `benarbejde/devices.csv` has a role code for this (`ANS`, "Ansible control node" in
`role_codes.csv`), and `generate_inventory.py` already turns an `ANS` row into a correct,
hostname-first `[site_devices]` entry in that site's own `<site>.ini`. `CLD` had that row;
`FRD` genuinely didn't — its control node had simply never been added to `devices.csv` at
all, which is the real reason it had no correct entry anywhere, hand-written or generated.
Added the missing row, regenerated, and `[ansiblehosts]` now copies the already-generated
line verbatim instead of a script re-deriving hostname and IP independently from local shell
state. See [Renumbering / Reworking Live Conventions](#renumbering--reworking-live-conventions)
above, step 1 — "find every place the old value is hardcoded," applied to data, not just to
code: before hand-writing a hostname+IP pair anywhere, check whether `devices.csv` already
states it.

---

## Dynamic Inventory Registration — `add_host`

A practical problem falls out of the rule above: a *brand-new* host being bootstrapped for
the first time isn't in `configs/inventory/<site>.ini` yet — it can't be, the whole point of
the run is to bring it to a known-good state so it *can* be added. But without being in a
group, it gets none of that group's `group_vars` (its Windows connection settings, its
domain controller variables, whatever the role needs).

The naive fix is to require the operator to hand-edit the `.ini` file before every first
run. That works, but it's exactly the kind of manual, error-prone step this repo tries to
design out — and for someone still learning Ansible, being told to edit an inventory file
correctly *before* they've successfully run their first playbook is a bad place to start.

The actual fix, used in `windows_bootstrap/playbooks/00-preflight.yml`, is Ansible's
built-in `add_host` module. It registers a host into a group **for the rest of the current
run only** — it never touches any file on disk, and the registration doesn't survive past
the `ansible-playbook` process exiting:

```yaml
- name: "[H2] Register into {{ _permanent_groups | join(', ') }} for the rest of this run"
  add_host:
    name:         "{{ inventory_hostname }}"
    groups:       "{{ _permanent_groups }}"
    ansible_host: "{{ static_ip }}"
  delegate_to: localhost
  become: false
```

**Corrected, 2026-09-19 — this section previously described `name: "{{ target_hostname |
upper }}"` here** (registering the *real, resolved* `EXA...` hostname as a brand-new host)
**and claimed that was "confirmed empirically" to let a later, separately-imported play's
`hosts:` pattern pick it up. That claim was wrong, and a real `site.yml` run against
`EXADCSFRD001` proved it wrong live**: `site.yml` chains every play with `import_playbook`,
and `import_playbook` resolves every play's `hosts:` line **at parse time, before any play
— including this one — has run a single task**. No `add_host` (or `set_fact`) partway
through one play can ever change what a *later, separately-imported* play's `hosts:`
pattern matches; that pattern was already fixed the moment `ansible-playbook` started.
(`windows_dc/site.yml`'s own header makes the identical point about why AD population
can't be chain-imported either — same underlying limitation, found independently there
first.) Verified properly this time with an isolated two-play test harness *before*
touching the real file: a play using `name: "{{ target_hostname | upper }}"` left a later
chained play still matching the original raw connection identifier, with none of the new
group's `group_vars` attached; changing it to `name: "{{ inventory_hostname }}"` — the
identity *this play itself* already resolved via `hosts: "{{ target_hosts | default(target
| default('all')) }}"` — fixed it, because every later play in the chain evaluates that
exact same expression against the exact same, unchanging CLI extra-vars.

Two things make the corrected version work:

1. **Registering under `inventory_hostname`, not a newly-resolved name.** Every play in
   the chain shares the identical `hosts:` expression, fed by the same CLI extra-vars —
   so registering group membership onto whatever identity *this* play already resolved to
   guarantees every later play, using that same expression, keeps matching a host that
   now actually has the right `group_vars` attached. `target_hostname` (the real,
   validated `EXA...` name) is unaffected by this change — it's still used for the
   rename task, role-code parsing, and every log message that displays it; it's just no
   longer this one `add_host` call's own identity.
2. **Registering into the most specific group is enough.** Adding a host to `windows_dc`
   correctly inherits every parent group's `group_vars` too (`windows_server` →
   `windows` → `windows_nodes`), including connection settings like
   `group_vars/windows_nodes/connection.yml`'s SSH user/key/shell — there's no need to
   also pass those as explicit `add_host` variables.

This means a genuinely new host can be bootstrapped with nothing more than
`-e target_hosts=<ip>` and correct group variables resolve from this point in the chain
onward — no pre-editing an `.ini` file, no bare-IP inventory hack that bypasses
`group_vars` entirely. The host still gets added to `configs/inventory/<site>.ini` for real
once bootstrap completes; `add_host` only covers the run that gets it there. Its
`inventory_hostname` stays whatever identifier the run started with (the raw IP, on first
contact) for the rest of that run — cosmetic log lines further down the chain will show
that IP rather than the real hostname; nothing functional depends on it changing mid-run.

**Practical takeaway, general beyond this one bug:** when a chain uses `import_playbook`
(static, resolved once at parse time) rather than `include_playbook`/`include_tasks`
(dynamic, resolved at run time), nothing any play does at runtime can influence which
hosts a *later* play in that same file targets. If a later stage needs to react to
something only known once an earlier stage has actually run, either resolve it before the
chain starts (extra-vars), or split it into a genuinely separate `ansible-playbook`
invocation — don't reach for `add_host`/`set_fact` and assume a later imported play will
see it, no matter how it's phrased.

---

## Bootstrapping the Base Nodes — A Worked Example From Nothing

Everything above is easier to follow with a real, concrete run through it. This section
walks through building CLD's core estate — the Ansible control node, the site firewall
(also the estate's WireGuard hub), and the first domain controller — starting from a bare
Proxmox hypervisor and nothing else. It ties together `benarbejde/` as the source of truth,
the inventory/`group_vars` mechanism, and `add_host` dynamic registration, all in one
concrete sequence rather than three separate abstract explanations.

**The starting point:** `EXAPVECLD001` (CLD's own Proxmox hypervisor) is already built —
imaged via its iLO BMC (`192.168.139.3`, HP iLO — can mount the Proxmox ISO as virtual
media) — but not yet Ansible-managed. It's currently reachable at `192.168.139.243`, a
provisioning-network address, not its real final one. *(Mounting the ISO by hand via iLO is
a manual step today — PXE-booting Proxmox directly is planned work, not yet built. Come back
to this once that lands.)* Nothing else exists yet: no Ansible control node, no firewall, no
domain. This is genuinely the chicken-and-egg case
`docs/proxmox/Procedure-PVE-Node-Onboarding.md` calls out — the fix for it is
`bootstrap/web/provision/ansibleme.sh`, a break-glass script that configures a box directly
over SSH without needing an existing Ansible control node to drive it.

One thing worth noting before starting: **creating a VM on a Proxmox host doesn't require
that host to be Ansible-onboarded at all** — `create-vm.py` (or the Proxmox web UI) talks
directly to the PVE API, which is already up on any built hypervisor regardless of whether
Ansible manages it yet. That's what breaks the apparent circularity below: every VM in this
walkthrough gets created on `EXAPVECLD001` while it's still sitting at its provisioning
address, `192.168.139.243`, onboarding it comes later as its own explicit step.

### 1. `EXAANSCLD001` — the Ansible control node itself

Create the VM on `EXAPVECLD001` (`192.168.139.243`) the same way
`docs/buildsheets/buildsheet-firewall.md`'s Step 1 does it for a firewall — `create-vm.py`
against the PVE API, boot order CD-ROM first. PXE/preseed installs Debian the same way it
does for every other Linux box in this estate (see `docs/bootstrap/bootstrapping.md`) —
`late_command.sh` already drops an `ansible` system user and the estate's SSH key onto it
during that same install, before anything Ansible-related has run. In this walkthrough the
box comes up on `192.168.69.222` — a DHCP lease from CLD's own LAN pool (`.100`–`.249` per
`address_policy.csv`), not the shared `192.168.139.0/24` provisioning network the firewalls
land on, since this VM was given a single NIC on CLD's LAN bridge rather than a dual-homed
WAN/LAN pair.

SSH in as `ansible` (the key's already there) and fetch the real bootstrap script from the
provisioning server:

```bash
ssh ansible@192.168.69.222
wget http://192.168.139.50/provision/ansibleme.sh
chmod +x ansibleme.sh
sudo ./ansibleme.sh
```

> The URL above is the *actual* git-tracked path (`bootstrap/web/provision/ansibleme.sh`) —
> worth flagging because `docs/buildsheets/buildsheet-firewall.md`'s equivalent `wget` for
> `firewallme.sh` omits the `/provision/` segment, which looks stale against the real file
> tree. Not fixed here — out of scope for this section — but don't copy that one literally.

`ansibleme.sh` is self-contained and interactive. In order, it: reconfigures this box's own
static IP (to `192.168.69.9`, per `devices.csv`'s `CLD,ANS,1,9` row — the same value
`begyndelse.json`'s `ansible_control` entry already states); generates the estate's Ansible
SSH keypair; clones this repo into `/home/ansible/example_music_infra` and symlinks
`ansible/` to `/home/ansible/ansible`; writes `ansible.cfg` and scaffolds
`configs/inventory/`; and offers to onboard PVE nodes and run a discovery scan of the rest of
the estate. Say no to both for now — those are the next two steps, done deliberately rather
than as part of this run.

**End state:** a real Ansible control node at `192.168.69.9`, with `ansible-playbook`
runnable from `~/ansible` against everything covered below.

### 2. `EXAPVECLD001` — onboarding the hypervisor everything else runs on

From `EXAANSCLD001`, onboard the hypervisor itself. It's still sitting at its provisioning
address, so this is exactly `proxmox/bootstrap-new-node.yml`'s documented case — a
freshly-preseeded node on DHCP getting its real identity for the first time:

```bash
ansible-playbook -i "192.168.139.243," -i configs/inventory \
  -e target="192.168.139.243" playbooks/proxmox/bootstrap-new-node.yml
```

You'll be asked to confirm the target hostname (`EXAPVECLD001`) and the derived static IP
before anything changes. That derivation matters here: `EXAPVECLD001` is CLD's standard PVE1
slot (`address_policy.csv`'s `PVE` role offset, `.5`) **within CLD's own LAN subnet**,
`192.168.69.0/24` — so the confirmed address is `192.168.69.5`, not a `192.168.139.x`
address. `configs/inventory/cld.ini` already has this exact entry
(`EXAPVECLD001 ansible_host=192.168.69.5`, generated straight from `sites.csv` — nothing to
hand-edit), and `docs/proxmox/Procedure-PVE-Node-Onboarding.md` uses this very host as its
own worked example. The `192.168.139.0/24` range is the shared provisioning network, never a
site's permanent address for anything other than a firewall's WAN face — worth being
precise about, since it's an easy mix-up.

The playbook renames the host, rewrites its networking to static, then chains straight into
the full `site.yml` stage chain (packages, ansible access, `/etc/example-music/`, scripts,
virt-tools, systemd units), rebooting once at the very end.

**End state:** `EXAPVECLD001` fully Ansible-managed at `192.168.69.5`.

### 3. `EXAFWLCLD001` — the site firewall and estate WireGuard hub

Create another VM on `EXAPVECLD001` (now itself onboarded, though that's not a prerequisite
— see the note above), PXE-installed the same way. In this walkthrough it comes up on
`192.168.139.188` — the shared provisioning network this time, since a firewall genuinely
needs a WAN-facing NIC there.

The committed inventory already has an entry for this host —
`configs/inventory/cld.ini` says `EXAFWLCLD001 ansible_host=192.168.139.69` — but that's its
*final* WAN address, not reachable yet on a from-scratch box. Run it plain, with **no**
`-e ansible_host=` override:

```bash
ansible-playbook -i configs/inventory \
  -e target=EXAFWLCLD001 \
  playbooks/firewallme/playbooks/90-firewall.yml --ask-vault-pass
```

`playbooks/ssh_preflight_with_fallback.yml` (imported automatically, before any of the
firewall role's own tasks run) already tries the box's permanent inventory address first,
and when that fails — exactly the from-scratch state here — tries
`192.168.139.<this site's own octet>` itself, deriving it straight from `sites.csv`, the
same way `00_preflight_1_derive.yml`'s own `fw_wan_static_ip` does. If it connects, it
persists that address via `set_fact` for the rest of the run. That's host-scoped and safe
— see the banner immediately below for exactly why that distinction matters.

> [!CAUTION]
> **Do not reach for `-e ansible_host=<ip>` on a firewall build unless the automatic
> fallback above has already genuinely failed.** It has silently broken hub registration
> on a real, live rebuild — confirmed 2026-12-08/09, `EXAFWLABD001` — and will do the exact
> same thing to any other firewall built with it, not just that one box.
>
> **Why:** `-e` extra-vars are the single highest-precedence variable source in Ansible,
> with no exception — higher than inventory, higher than facts, higher than task-level
> `vars:`. `10_register_spoke_on_hub.yml` delegates straight to the hub's bare IP
> (`fw_wg_hub_ip`, e.g. `192.168.139.69`), which has no inventory entry of its own. With a
> global `-e ansible_host=<override>` in play, that override wins for *that* delegated
> connection too — so the registration task ends up running against the spoke itself
> instead of the hub, silently writing a nonsensical self-referential peer block to the
> spoke's own `wg0.conf` while the hub's copy never gets the spoke's real key. No error,
> no failed task — `wg show` just never shows a real handshake, and nothing else about the
> run looks wrong. A `-vvv` trace (`ESTABLISH SSH CONNECTION`) is the only way to actually
> see it happening.
>
> **If the automatic fallback genuinely doesn't work** (site missing from `sites.csv`,
> hostname-parsing failure, or some other reason `ssh_preflight_with_fallback.yml` can't
> derive the WAN candidate itself), use a temporary, host-scoped
> `configs/inventory/host_vars/<HOSTNAME>.yml` with `ansible_host: <ip>` instead — same
> effect, but scoped to that one host's own variable resolution, so it can never leak into
> a delegated connection to a different host. Delete the file once the box's permanent
> address is reachable normally.

CLD is the estate's black site, so the role asks its extra black-site `CONFIRM`, then — as
of the WireGuard hub-bootstrap work landed 2026-07-18 — detects that this host has no
existing `/etc/wireguard/private.key` and asks a further, CLD-only prompt: *"No existing hub
config found on EXAFWLCLD001 (CLD) — set it up now?"* Answer `CONFIRM`. That's what actually
triggers key generation and the `wg0.conf` `[Interface]` write for a from-scratch hub — it
used to be silently skipped for CLD unconditionally, full stop. WAN mode is forced static
here (mandatory for the black site); the role derives `192.168.139.69` and asks you to
confirm it, matching `192.168.139.<CLD's site-octet, 69>`, the same convention every other
site's WAN address follows.

**End state:** `EXAFWLCLD001` is the estate's WireGuard hub, static WAN `192.168.139.69`,
tunnel address `10.0.69.1`, ready to accept spokes.

> [!IMPORTANT]
> **Two prompts near the end of this run need a specific answer on a fresh build: "Activate
> WAN interface now?" and "Reboot at the end of this run?" — answer N to both.** The live SSH
> session this Ansible run is using *is* the provisioning-network connection, on the exact
> interface those two prompts offer to reconfigure or restart out from under it — doing
> either mid-run risks dropping the session before the run finishes, the same risk the WAN
> prompt's own warning text names directly.
>
> Confirmed live, 2026-12-09 (`EXAFWLABD001`, full untagged re-run): answering N to both
> completes the whole run cleanly in one pass — nftables, WireGuard, hub registration, SSH
> hardening/MOTD, Cockpit, finish, all of it (`ok=213 changed=29 failed=0`, zero failures) —
> leaving only WAN activation, `dnsmasq`, and `wg-quick@wg0` enabled but deferred.
>
> **Finish with one plain, manual `reboot`** once the run completes — not a second
> `ansible-playbook` invocation; this one run already did everything. The reboot is what
> actually brings up WAN, starts `dnsmasq`/`wg-quick@wg0`, and applies the `.link`
> interface-pinning files, all together, in the right order. Verify afterward (`ping`/`ssh`/
> `wg show`) rather than re-running the playbook — it would just confirm "no change"
> everywhere, since this is already idempotent.

### 4. `EXADCSCLD001` — the first domain controller (forest root)

Create a Windows Server VM on `EXAPVECLD001`, install via the estate's unattend answer file
(see `docs/bootstrap/bootstrapping.md`'s Windows section), and once it's reachable over
SSH after OOBE (this estate's real connection method for Windows hosts — see
`group_vars/windows_nodes/connection.yml`; OpenSSH is installed and enabled automatically by
`SetupComplete.cmd` → `Install-OpenSSH.ps1` as part of the unattend chain, not WinRM), run
the DC onboarding chain from `EXAANSCLD001` — as **two separate `ansible-playbook`
invocations**, not one. `windows_dc/site.yml` does not chain or include
`windows_bootstrap/site.yml` in any way — they are entirely separate `import_playbook`
chains, each with their own play. Running only the second command below skips rename,
static-IP assignment, DNS, and every hardening/tooling stage entirely, leaving a broken,
half-built DC. This two-step split is documented in `windows_dc/site.yml`'s own header, and
was confirmed live end-to-end building `EXADCSFRD001`, 2026-09-21.

**Step 1 — generic bootstrap** (rename, static IP, DNS, Chocolatey packages, hardening):

```bash
ansible-playbook -i "<its-current-reachable-address>," -i configs/inventory playbooks/windows_bootstrap/site.yml \
  -e target_hosts=<its-current-reachable-address>
```

**The trailing-comma `-i "<ip>,"` is not optional.** `windows_bootstrap/site.yml` chains
every play via `import_playbook`, which resolves each play's `hosts:` line once, at parse
time, for the whole file (the same parse-time behaviour documented under
[Dynamic Inventory Registration](#dynamic-inventory-registration--add_host) below). `-e
target_hosts=<ip>` only sets a variable — with just `-i configs/inventory` loaded, a raw
IP that isn't already a real inventory host never matches anything, so Ansible prints
`[WARNING]: Could not match supplied host pattern, ignoring: <ip>` once and **every single
play in the chain silently matches zero hosts** — a run that looks complete (every play
header prints, every `vars_prompt` question gets asked) but touches nothing at all, with a
blank `PLAY RECAP`. Real live incident, 2026-10-10, building `EXADCSCLD001`: this exact gap
(command missing the comma-IP form) produced precisely that — a clean-looking full run that
changed nothing on the box. `-i "<ip>,"` is what actually registers the raw IP as a real,
matchable host; `-i configs/inventory` alongside it is still needed for `group_vars/` to
resolve. `windows_bootstrap/site.yml`'s own header usage comment has documented this exact
two-`-i` form the whole time — this section's command had drifted from it.

*Correction, 2026-10-04: an earlier version of this note wrongly claimed `--limit` couldn't be
used on this first-ever run at all. Verified directly: `--limit <dhcp-ip>` (the same value
already in `-i`) works fine here too — `00-preflight.yml`'s `add_host` task keeps the box
under its original bare-IP identity throughout this run, never renaming it to the real
hostname at the Ansible-inventory level. It just adds nothing: a single-entry ad-hoc inventory
has no second host to protect against in the first place. See the "Targeted Runs" section
below for the day-2 form, where `--limit` genuinely matters.*

`00-preflight.yml` asks for the real hostname (`EXADCSCLD001`) and the static IP to assign.
That IP is `192.168.69.10` — `sites.csv`'s own `DC` column for CLD already states this
directly, no derivation needed. Being first-in-forest means DNS resolution falls back to
BIND9 (`192.168.139.8`, the estate's `EXADNSVRK001`) until this DC promotes itself and
becomes its own DNS server. `00-preflight.yml`'s own `add_host` (see
[Dynamic Inventory Registration](#dynamic-inventory-registration--add_host) above) registers
the renamed box into `windows_nodes` (and its parent groups) so the *rest of this same
`windows_bootstrap` run* — Chocolatey packages, hardening, guest tools, and so on — can
target it correctly after the rename/reboot. That registration does not, and cannot, carry
over into a later, separately-invoked `site.yml`; it only exists for the lifetime of this one
process.

> **Don't trust the pre-flight summary alone as proof a decision was applied.** A fact like
> `dns_primary` being computed correctly by `00-preflight.yml` is not the same as it having
> been *written* to the box — the task that actually calls `netsh interface ip set/add dns`
> sits behind its own `when:` condition, and a real incident (2026-09-21, `EXADCSFRD001`)
> had that condition gated on `ip_needs_change` alone, so a DNS-only change silently never
> applied on a re-run where the IP was already correct. Always check the real, live state
> (`ipconfig` on the box) before declaring a change successful, not just the summary that
> decided it.

**Step 2 — DC promotion**, once step 1 has finished and the box has rebooted under its final
hostname/IP:

```bash
ansible-playbook -i configs/inventory playbooks/windows_dc/site.yml \
  -e target=EXADCSCLD001
```

This chain asks whether this is the first DC in the forest (**yes** — nothing exists yet),
then runs only the DC-specific stages (`windows_dc/playbooks/00-dc-preflight.yml` onward) —
`Install-ADDSForest`, not a join, since this is the forest root.

**End state:** the `jukebox.internal` forest exists, with `EXADCSCLD001` as its first DC at
`192.168.69.10`.

### A gotcha: manually preparing a Windows box for Ansible (skipping the unattend chain)

Every real, automated Windows build (autounattend → `SetupComplete.cmd` →
`bootstrap/web/windows/Install-OpenSSH.ps1`) already installs OpenSSH Client and Server,
starts `sshd`, **and** opens the Windows Firewall for inbound TCP/22 — all four steps,
idempotently, every time.

Sometimes you need a quick, one-off Windows box outside that chain — a manual test VM, a
hand-built ARM64 install to test something specific, whatever — and it's tempting to just
run the OpenSSH bits yourself in an interactive PowerShell session:

```powershell
Add-WindowsCapability -Online -Name OpenSSH.Client~~~~0.0.1.0
Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
Set-Service -Name sshd -StartupType 'Automatic'
Start-Service sshd
```

**This is not enough on its own.** Those four commands install and start `sshd`, but they do
nothing to the Windows Firewall — by default, nothing allows inbound TCP/22, so `sshd` sits
there listening and every connection attempt from outside the box is silently dropped at the
firewall. From the Ansible control node's side this doesn't look like a clean "connection
refused" — it can present as Ansible's own connection worker hanging and then crashing
outright ("A worker was found in a dead state"), which sends you looking for bugs in
`ansible-core`, `sshpass`, or the control node itself, when the real problem is one missing
firewall rule on the target. Confirmed live, 2026-09-17, EXAANSFRD001 → a manually-built
ARM64 Windows Server 2025 box on the FRD test network — exactly this symptom, exactly this
cause. A plain manual `ssh` login from the control node (bypassing Ansible/`sshpass`
entirely) is the fastest way to tell the two apart: if that hangs or is refused too, it's the
firewall; if it connects fine but Ansible still dies, look elsewhere.

The missing piece — the same rule `Install-OpenSSH.ps1` already creates automatically:

```powershell
if (!(Get-NetFirewallRule -Name "OpenSSH-Server-In-TCP" -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -Name 'OpenSSH-Server-In-TCP' -DisplayName 'OpenSSH Server (sshd)' `
      -Enabled True -Direction Inbound -Protocol TCP -Action Allow -LocalPort 22
}
```

If you're building a Windows box by hand outside the unattend chain, run
`bootstrap/web/windows/Install-OpenSSH.ps1` directly instead of retyping the individual
commands — it's idempotent, already includes the firewall rule, and is the same script the
real automated path relies on.

### 5. Proving WireGuard end-to-end — `EXAFWLFAL001`

With CLD's hub genuinely up, the next firewall built anywhere is the real end-to-end test.
`EXAFWLFAL001` comes up on `192.168.139.237` this time — a DHCP lease from the same shared
provisioning network as CLD's own firewall used earlier, not its final address. Same
pattern as step 3 — run it plain, **no** `-e ansible_host=`:

```bash
ansible-playbook -i configs/inventory \
  -e target=EXAFWLFAL001 \
  playbooks/firewallme/playbooks/90-firewall.yml --ask-vault-pass
```

> [!CAUTION]
> See the identical banner in Step 3 above before reaching for `-e ansible_host=` here —
> it will hijack this exact host's own hub-registration delegate_to (`10_register_spoke_on_
> hub.yml`, delegating to `192.168.139.69`) the same way it did live on `EXAFWLABD001`. The
> automatic WAN-IP fallback below is the safe path for every firewall build, FAL included.

`playbooks/ssh_preflight_with_fallback.yml` tries FAL's permanent inventory address first,
then `192.168.139.76` (FAL's own site-octet, derived from `sites.csv`) when that fails —
same mechanism as Step 3, persisted via `set_fact`, never a global extra-var.

FAL isn't the black site, so this one's simpler: WAN derives to `192.168.139.76` (FAL's own
site-octet), WireGuard role defaults to `spoke`, hub site defaults to `CLD`. Once the role
finishes, `10_register_spoke_on_hub.yml` automatically registers `EXAFWLFAL001` as a peer on
`EXAFWLCLD001` — delegating straight to `192.168.139.69` — and (as of the same 2026-07-18
work) checks that hub is actually reachable on port 22 first, deferring cleanly with a clear
message rather than failing raw if CLD isn't up yet.

> [!IMPORTANT]
> Same two end-of-run prompts as Step 3, same answer — see the `[!IMPORTANT]` banner there
> ("Activate WAN interface now?" / "Reboot at the end of this run?", **N** to both, then one
> plain manual `reboot` once the run completes). Applies to every fresh firewall build, not
> just CLD.

> The spoke's own tunnel IP (default `10.0.<site-octet>.1`, offered at the prompt) is what
> gets written into the hub's `[Peer]` `AllowedIPs` and used in the live `wg set` call — as of
> `6c3527b` (2026-07-24) this is validated as a real IPv4 address before either happens.
> Before that fix, anything mistyped or pasted into that prompt propagated unchecked all the
> way to a live `wg set` command on the hub, which failed with an opaque non-zero exit instead
> of a clear error at the point of bad input.

Verify the tunnel from either end:

```bash
sudo wg show                    # both ends — look for a recent handshake
ping -c 3 10.0.69.1              # from FAL, to CLD's hub tunnel address
```

> **This is not enough on its own — verify real LAN-to-LAN traffic too.** A recent handshake
> and a successful ping to the hub's own tunnel address prove the tunnel is up; they do **not**
> prove a spoke can actually reach anything *behind* the hub's LAN. Found live 2026-07-24,
> `EXAFWLBRT001` → `EXAFWLCLD001`: `wg show` looked perfect on both ends, and the spoke could
> even reach the hub's own firewall LAN IP directly — but every real LAN client behind the hub
> (`EXAANSCLD001`, `EXADCSCLD001`) was 100% unreachable, port `filtered`. Root cause:
> `07_nftables.yml`'s `wg0` forward rules were gated `and not fw_is_black_site` — since CLD
> *is* the black site, the one hub node had zero rules permitting `wg0 → LAN` forwarding, so
> its own `policy drop` silently ate every packet. Fixed in `19dd5da`; every build from that
> commit onward is unaffected, but the lesson stands regardless — always finish a WireGuard
> verification with a real LAN-client test, not just a tunnel-level one:
> ```bash
> ping -c 4 192.168.69.9          # from the spoke, to a real host behind the hub's LAN
> nmap -p22 -Pn 192.168.69.9      # -Pn matters: ICMP alone can look like "host down"
> ```

**What this whole walkthrough demonstrates:** `benarbejde/` as the single source of truth
(every address above came from `sites.csv`, `devices.csv`, or `address_policy.csv` — none
were invented), `add_host` resolving group membership for a host that doesn't exist in any
`.ini` file yet, and the same core idea — a fresh box reachable only by its temporary address
becoming a fully-managed, correctly-configured estate member — playing out identically
across a Debian firewall, a Debian hypervisor, and a Windows domain controller.

---

## Adding Additional Domain Controllers

[Section 4](#4-exadcscld001--the-first-domain-controller-forest-root) above builds the
*first* DC for a brand-new forest. This section covers the different, more common case:
a site needs its own DC, and the domain **already exists**, built and running elsewhere.
Real worked example, `EXADCSCLD001` being added to `jukebox.internal` while
`EXADCSGOT001` already holds the forest.

**Worth being honest about up front**: this is not read-only against the existing forest.
Promoting an additional DC means the DC you replicate from receives real inbound AD
replication (the new DC's own computer account, SPNs, and so on) — normal multi-master AD
behaviour, not a bug, but a genuine write on the existing DC, not nothing. If you're
snapshotting the existing DC first as a safety net before doing this, that's the right
instinct, not overcaution.

### Step 0 — manual OpenSSH bootstrap (plain GUI installs only)

If the box went through the real autounattend → `SetupComplete.cmd` chain (see
[Bootstrapping the Base Nodes](#bootstrapping-the-base-nodes--a-worked-example-from-nothing)
above), OpenSSH is already installed and listening — skip to Step 1. A **plain, manual GUI
install** skips that chain entirely, so nothing has installed OpenSSH yet and Ansible has
no way to reach the box at all. On the box's own console or RDP, in an elevated PowerShell:

```powershell
Invoke-WebRequest -Uri http://192.168.139.50/windows/Install-OpenSSH.ps1 -OutFile C:\Install-OpenSSH.ps1
powershell.exe -ExecutionPolicy Bypass -File C:\Install-OpenSSH.ps1
ipconfig   # note the current DHCP address -- needed for Step 1
```

This is the exact same, self-contained, idempotent script the automated path already runs
(see ["A gotcha" above](#a-gotcha-manually-preparing-a-windows-box-for-ansible-skipping-the-unattend-chain)
for why retyping the four commands by hand instead isn't enough — it never opens the
firewall rule on its own).

### Step 1 — generic bootstrap

```bash
ansible-playbook -i "<the-DHCP-address-from-ipconfig>," -i configs/inventory playbooks/windows_bootstrap/site.yml \
  -e target_hosts=<the-DHCP-address-from-ipconfig> --ask-vault-pass
```

**The `-i "<ip>,"` (trailing comma) is required, not decoration.** Without it, the raw
DHCP IP never matches as a real host and the whole chain silently runs against zero
hosts — see the real incident callout under Section 4's own Step 1 above, where this
exact gap hit live building this same host.

Two prompts worth knowing the real meaning of, specific to this scenario:

- **"Is this the FIRST domain controller being built for this site?"** — this is a
  per-*site* DNS decision (see `00-preflight.yml`'s own "DNS decision" header comment), not
  a per-forest one. Answer **yes** if the target site has never had its own DC before
  (true for CLD here) — it only decides whether this run temporarily uses BIND9-only DNS
  or an existing hub DC's DNS until promotion sorts out real AD DNS. It does **not** make
  this host a forest root; that's a completely separate question, asked in Step 2.
- **Static IP to assign** — use the site's own `DC` column in `sites.csv`, not a guess
  (`192.168.69.10` for CLD, confirmed directly against the real file before advising it).

### Step 2 — DC promotion

```bash
ansible-playbook -i configs/inventory playbooks/windows_dc/site.yml \
  -e target=<hostname> --ask-vault-pass
```

- **"Is this the first DC in the AD Forest?"** — answer **no** here, truthfully, since a
  real forest already exists elsewhere. This only matters if nothing reachable is found —
  `dc_source_resolution.yml` probes every real DC in `devices.csv`/`ad_computers.json` on
  TCP/389 first, and a reachable candidate **always** wins over this answer regardless, with
  a loud warning printed if you answered "yes" anyway and one turned up. Candidates come
  from the union of `devices.csv`'s real DCS rows and `ad_computers.json`'s `Enabled: true`
  DCS records — this dual-source lookup exists specifically because a *standard* site's own
  DCS (GOT included) deliberately never gets a `devices.csv` row once built, only
  `ad_computers.json` does (see `dc_source_resolution.yml`'s own 2026-09-28 changelog entry
  for the live incident that found this gap, caught before it could block this exact kind
  of build).
- Promotion runs `Install-ADDSDomainController` (an additional DC), never
  `Install-ADDSForest`, as long as a source was found — `20-dc-promote.yml` branches on
  `dc_is_forest_root`, which `dc_source_resolution.yml` only ever sets `true` when nothing
  was reachable at all.
- `30-dc-replicate.yml` forces a full sync (`repadmin /syncall /AdeP`) and reports FSMO
  placement — **report only, it never moves a role**. `40-dc-summary.yml` runs
  `dcdiag /test:replications /test:dns /test:fsmo /test:netlogons` as the final health
  check.

### Step 3 — verify, don't just trust a clean recap

A clean `failed=0` recap is proof nothing crashed, not proof FSMO placement is still what
you expect (see the [AD Troubleshooting](#ad-windows_adschema-troubleshooting-one-liners)
section's own closing caution — the same discipline applies here):

```powershell
netdom query fsmo      # should still show the EXISTING forest's DC for all 5 roles
repadmin /showrepl     # confirm a clean two-way replication partner link
```

### Filing a generated or typed DSRM password into KeePass

**As of 2026-10-12, this now happens automatically.** `00-dc-preflight.yml`'s Phase F
files the finalised DSRM password (typed or generated) straight into KeePass itself, via
the shared `ansible/tasks/keepass_credential_sync.yml` task — the same add-not-overwrite
mechanism described below, just invoked by Ansible rather than by hand. The three-source
check-then-refuse-to-generate safety logic deciding *whether* to generate a password at
all is unchanged; only the filing step is new. Nothing further to do after a normal run —
check the vault directly at `Infrastructure/<SITE>/<HOSTNAME>-dsrm` to confirm.

The manual path below still works and is worth knowing for any older run, or any DC built
before this change, or simply to double-check the vault by hand:
using `benarbejde/kpcli_wrapper.py` — confirmed against the real script before writing
this (it's interactive-only by design: never accepts the database password or the entry's
own password as a CLI argument, so neither ever lands in shell history or a process list):

```bash
python3 benarbejde/kpcli_wrapper.py /home/ansible/KeePassXC/ExampleMusic.kdbx \
  add "Infrastructure/<SITE>/<HOSTNAME>-dsrm" dsrm
```

It prompts **twice**, in this order:

1. `Enter KeePass password:` — the vault's own master password (not the DSRM one)
2. `Entry password:` — the actual DSRM password, typed or pasted here

Both use `getpass` (hidden input, nothing echoed). `add_entry` checks whether that exact
path already exists first (`show`, then `edit` if found, `add` if not) — meaning a second
run against the *same* path will silently overwrite whatever's there rather than refusing,
unlike `keepass_credential_sync.yml`'s own mechanism (which always adds a new,
separately-marked entry, suffixed with the date *and time* since 2026-10-12 to avoid a
same-day collision, instead of overwriting). Confirmed live, 2026-10-10, filing
`EXADCSCLD001`'s own DSRM password this way for the first time, back when this was still
a manual-only step.

### Transferring FSMO roles to an existing, healthy DC

Still deliberately manual, change-controlled, and never automated here — same reasoning
as above, don't fold it into the same session as a fresh promotion. Real worked example,
2026-10-12: all 5 FSMO roles moved from `EXADCSGOT001` to `EXADCSCLD001` (both already
healthy, established DCs; CLD had been promoted and running for two days by this point,
not a same-session promotion+transfer).

**Verify health on both DCs first — don't rush straight to the transfer.** At minimum:

```powershell
netdom query fsmo        # on the current holder -- confirms who holds what today
repadmin /showrepl       # on BOTH DCs -- confirms clean, recent, two-way replication
dcdiag /q                # on BOTH DCs
```

If either DC was recently rebooted, give it time and re-check rather than transferring
onto (or off) an unstable box — a real post-crash recovery hit CLD during this exact
session: an unclean reboot caused a genuine, confirmed clock-skew-driven Kerberos failure
(`KRB_AP_ERR_TKT_NYV`, "ticket not yet valid") that broke replication in both directions
for roughly 20 minutes until Windows Time self-corrected from the domain hierarchy
(`w32tm /query /status` showed `Source: <PDC>`, confirm a recent `Last Successful Sync
Time`). `DFSR` was also found `Stopped` on the then-PDC-holder post-reboot — worth an
explicit `Get-Service DFSR` check and a `Start-Service DFSR` if so; a healthy DC should
never show this stopped.

**One known, benign anomaly to expect and not be alarmed by**: `dcdiag`'s
`KnowsOfRoleHolders` test (and, by extension, `RidManager`/`LocatorCheck`) may fail with
`DsBindWithSpnEx() failed with error 5, Access is denied` between these two specific DCs,
in **both directions**, regardless of which one currently holds which role. Confirmed
live: SPNs were intact (`setspn -L <hostname>`, including the DRS GUID-based SPN),
`setspn -X -F` found zero duplicate SPNs forest-wide, and `ADWS`/`NTDS`/`Netlogon`/`kdc`
were all confirmed `Running` on both sides throughout. This is a narrow legacy RPC-bind
path, not a real health problem — `repadmin`'s own replication check (the thing that
actually matters) stayed clean the entire time this was present. A fresh logon session
does not clear it, ruling out a stale cached Kerberos ticket as the cause; root cause
remains genuinely unconfirmed.

**The safe way to confirm the modern transfer path isn't affected by that legacy quirk**:
probe with one low-impact role first, rather than all 5 at once:

```powershell
Move-ADDirectoryServerOperationMasterRole -Identity <NEW-HOLDER-HOSTNAME> -OperationMasterRole RIDMaster
```

It prompts for confirmation — read it, don't `-Force` through it. Verify on **both** DCs
before continuing:

```powershell
netdom query fsmo
dcdiag /q
```

Confirmed live: `Move-ADDirectoryServerOperationMasterRole` (ADWS-based) completed cleanly
and was correctly reflected on both DCs — including each DC's own internal FSMO-ownership
bookkeeping (the role no longer appeared in the losing DC's `KnowsOfRoleHolders` warning
list) — **despite** the legacy `DsBindWithSpnEx` anomaly above being present throughout.
That cmdlet does not use the same legacy RPC path `dcdiag` exercises for that specific
test. Once confirmed, transfer the rest the same way:

```powershell
Move-ADDirectoryServerOperationMasterRole -Identity <NEW-HOLDER-HOSTNAME> `
  -OperationMasterRole SchemaMaster,DomainNamingMaster,PDCEmulator,InfrastructureMaster
```

Final verification, on both DCs: `netdom query fsmo` should show the new holder for all 5
roles, `repadmin /showrepl` should stay clean, and the former holder should remain a
normal, healthy, replicating DC — no demotion, no decommission, nothing else changes
about it.

**Populating AD with demo data (`populate_ad`).** Answer "no" at the Step 2 prompt and run
it later, separately, if wanted — it's additive-only and never auto-chained. If you do run
it later against a DC, leave `40-ad-computers.yml`'s `exclude_dc_computer_accounts` prompt
at its default ("yes") — a real incident (`docs/INCIDENT-LOG.md`'s
`INC-2026-09-26-GOT-DC-DISABLE`) disabled a live DC's own computer account by running
`populate_ad` without this guard, which silently broke that DC's secure channel until its
next reboot. The default now protects every DC's own computer account unconditionally;
typing "no" there is the only way to turn that protection off.

### Setting up KeePass automation on an additional control node

Found live, 2026-10-12, rebuilding `EXADCSFRD001` from `EXAANSFRD001`: the KeePass
check-defer-write automation (`ansible/tasks/keepass_credential_sync.yml`, used by
`windows_dc`/`windows_bootstrap`'s own KeePass sync tasks) needs a local, unattended-readable
copy of the vault's master password and the vault itself —
`benarbejde/.keepassxc_master_password` and `KeePassXC/ExampleMusic.kdbx`. Neither is
git-tracked (both are correctly gitignored, deliberately manual per
`docs/Example Music Limited — KeePassXC CLI Automation.md` §8a.4), and neither was ever set
up on `EXAANSFRD001` — a control node other than the main one — so the very first playbook
run that touched a KeePass-sync task failed with a `no_log`-censored "unknown error" trying
to read a file that simply didn't exist.

`bootstrap/web/provision/ansibleme.sh`'s Section 6c (added the same day) now handles this
during normal control-node bootstrap, offering two paths: type in an existing vault's master
password (if a real vault already exists elsewhere and gets copied here separately), or —
only when explicitly confirmed no vault exists anywhere in the estate yet — generate a fresh
password and create a brand new, empty vault right there with `keepassxc-cli`. **This is
never a way to rotate an existing shared vault's password** — doing that would break every
other control node's own copy of it until each one is manually updated to match; the
generate path only ever creates a genuinely new, standalone vault.

If you need to do this by hand (re-running the whole bootstrap script just for this one
section is overkill, and the manual commands are useful for understanding what Section 6c
actually does), for a fresh, standalone vault on this control node specifically:

```bash
# Confirm keepassxc-cli is actually available first
keepassxc-cli --version

# Generate a strong master password
MASTER_PW=$(keepassxc-cli generate -L 32 -l -U -n -s --exclude-similar)

# Ensure both directories exist
mkdir -p ~/example_music_infra/benarbejde ~/KeePassXC

# Create the new, empty vault (prompts for password twice internally, piped here)
printf '%s\n%s\n' "$MASTER_PW" "$MASTER_PW" | keepassxc-cli db-create -p ~/KeePassXC/ExampleMusic.kdbx

# File the master password alongside it
printf '%s\n' "$MASTER_PW" > ~/example_music_infra/benarbejde/.keepassxc_master_password
chmod 600 ~/example_music_infra/benarbejde/.keepassxc_master_password ~/KeePassXC/ExampleMusic.kdbx

# Show it once so you can write it down now -- this is the only time it's displayed
echo "New vault master password: $MASTER_PW"

# Verify it actually unlocks before trusting it
cat ~/example_music_infra/benarbejde/.keepassxc_master_password | keepassxc-cli ls ~/KeePassXC/ExampleMusic.kdbx

unset MASTER_PW
```

The final `keepassxc-cli ls` should print nothing — an empty, freshly created vault has no
entries yet, which is success, not a failure. Both file paths use `~/example_music_infra/`,
not `~/benarbejde/` — `~/ansible` is a symlink into `~/example_music_infra/ansible` (see
[Bootstrapping the Base Nodes](#bootstrapping-the-base-nodes--a-worked-example-from-nothing)
above), but there is no equivalent symlink for `benarbejde/`; it only ever exists at the
real repo root. Checking the wrong path here was a real mistake made live the same day,
caught before it caused further confusion — worth remembering if a `ls ~/benarbejde/...`
ever reports "No such file or directory" and looks like a missing file rather than a
wrong path.

If a vault *already* exists elsewhere in the estate and should be copied here instead of
generating a new one, how you transfer those two files across is your own call given how
sensitive they are — not something to automate without thinking about it first.

---

## Onboarding a TrueNAS NAS/SAN — Worked Example (`EXANASFAL001`)

TrueNAS is a per-site standard-slot role (`EXANAS<SITE>001`, always `.19`), like Proxmox —
but unlike every other base node in this guide, its own *install* is manual, by design:
Robert completes TrueNAS SCALE's web-UI first-run wizard (admin password, a reachable IP,
SSH service) by hand first, and only then does `playbooks/truenas/site.yml` ever touch the
box. SSH isn't reliably enabled by that wizard, so the first real step is a REST API call —
not SSH — to turn it on:

```bash
ansible-playbook playbooks/truenas/site.yml \
  -i configs/inventory --limit EXANASFAL001 --user=truenas_admin -k
```

`-k` prompts for `truenas_admin`'s password once; the playbook then prompts again,
separately, for the REST API credentials and for the box's *current* reachable address (its
DHCP lease right now — not the final `.19` it's about to move to). Those are genuinely
different things asked at different points, even though they're usually the same value in
practice: the REST call happens over HTTPS with its own credentials, while the SSH
connection that follows for the rest of the chain is a completely separate login. The whole
chain is one invocation: REST bootstrap (enable SSH, align the IP) → preflight (hostname/site
lookup) → create the `ansible` automation account and a dedicated data pool → done.

> **The single most important general lesson from this one, not specific to TrueNAS:**
> `--user=truenas_admin` on the command line did **not** take effect for the real SSH
> connection, even though it's right there on the command line. `group_vars/all/main.yml`
> sets `ansible_user: ansible` for every host in the estate, and **inventory variables beat
> command-line values** in Ansible's own documented precedence order — `--user`/`-u` is the
> single *lowest*-precedence source there is, below every `group_vars`/`host_vars` file.
> `Gathering Facts` failed `Permission denied (publickey)` trying `ansible@<ip>` — an account
> that didn't exist yet on the box — instead of connecting as `truenas_admin` the way the
> command line asked. Fixed with a new, narrowly-scoped `group_vars/truenas_servers/main.yml`
> rather than touching `group_vars/all`, so no other host group was affected. Worth
> remembering any time `--user`/`-u` on the command line seems to be silently ignored: check
> what the inventory itself says first, before assuming the CLI flag is broken.

Everything past that first connection was genuinely new ground the first time it ran for
real — automated pool creation (TrueNAS's own REST API, since no Ansible module for it
exists), a real third-party collection bug in `arensb.truenas.user` that silently dropped a
parameter it was given, and a VM-only quirk where QEMU/KVM virtual disks share no serial
number at all by default, which TrueNAS's own ZFS layer flatly refuses to build a pool from.
None of that is beginner material — it's mentioned here only so a reader hitting something
odd on a NAS box knows this chain has real history worth checking (`git log
ansible/playbooks/truenas/`) before assuming they've found something new.

---

## Real-World Invocations — Day 2: Already-Onboarded Hosts

Everything above is day 0 — a box with no history, reachable only by a temporary address,
becoming a managed estate member for the first time. Once a host is genuinely onboarded
(a real, correct `.ini` entry, DNS resolves its hostname, the `ansible` key already works),
the same playbooks get invoked differently: no `-e ansible_host=` override, no `add_host`
dance — just `-e target=<hostname>`, or nothing at all if the group default is right. Three
real invocations from this estate's own operational history, each chosen because something
about it isn't obvious from the command alone.

### Firewall — a routine re-run against a host that already exists

```bash
ansible-playbook -i configs/inventory playbooks/firewallme/playbooks/90-firewall.yml \
  -e target=EXAFWLCLD001 --ask-vault-pass
```

That's the whole difference from the from-scratch form in step 3 above — no `ansible_host`
override, because `configs/inventory/cld.ini` already resolves `EXAFWLCLD001` to its real,
final address. Every prompt in `00_preflight_3_ask.yml` still runs the same way; nothing
about being a re-run skips them.

One thing worth knowing before running this against more than one host at once (leaving
`target` unset, or pointing it at a group): `90-firewall.yml`'s main play carries `serial: 1`
(added 2026-07-31). Every prompt in that role is an `ansible.builtin.pause` task, and pause
does not reliably register a separate answer for each host in a parallel batch — confirmed
live, in a different play, back on 2026-07-16 (see `ssh_preflight_with_fallback.yml`'s own
header) — only one host in the batch actually gets what you type; every other host silently
inherits the same answer. A single `-e target=<host>` run was never affected (one host in the
batch either way); `serial: 1` only changes what happens the moment more than one firewall is
targeted in the same invocation, turning that from a silent correctness bug into a proper
one-host-at-a-time pass.

### Order of operations for a firewall that needs Zabbix fixed or added

Three separate playbooks, each with its own job, and they only work in one order — confirmed
live, 2026-10-30, while chasing `INC-2026-10-30-WG-ALLOWEDIPS`:

```bash
ansible-playbook -i configs/inventory playbooks/linux/tools.yml --limit <hostname> --ask-vault-pass
ansible-playbook -i configs/inventory -e target=<hostname> playbooks/firewallme/playbooks/90-firewall.yml --ask-vault-pass --limit=<hostname>
ansible-playbook -i configs/inventory playbooks/zabbix/zabbix_agent.yml --limit <hostname> --ask-vault-pass
```

Why this order, not some other one:

- **`linux/tools.yml` is a one-time prerequisite, not a routine step.** It lays down
  `/etc/example-music/sites.csv` and friends — the shared reference files `90-firewall.yml`
  (and every other Linux module) assumes are already there. `90-firewall.yml` imports
  `playbooks/check_linux_baseline.yml`, which hard-aborts the *entire run* (`any_errors_fatal:
  true`) if that marker file is missing on the target. If a firewall was ever built or
  provisioned at all, this has almost certainly already run against it — you'll see this task
  reported as `skipped`, not `changed`, which just means the marker was already there. Only run
  `tools.yml` again here if the firewall genuinely predates its own baseline (rare), or the
  abort message tells you to.
- **`firewallme/playbooks/90-firewall.yml` comes second because it's what makes the host
  actually reachable and correctly routed**, not because Zabbix depends on it directly —
  `zabbix_agent.yml` imports neither `check_linux_baseline.yml` nor the SSH-fallback preflight
  at all, so nothing in it technically requires this step. What it does require is a
  *connection*. On 2026-10-30, `EXAFWLABD001` and `EXAFWLFAL001` both failed Zabbix
  registration for hours — not because of anything Zabbix-specific, but because neither was
  genuinely reachable from the Ansible control node until `90-firewall.yml` carried a real fix
  for the estate's WireGuard hub trust list and each spoke's own return route. Running
  `zabbix_agent.yml` against a firewall that `90-firewall.yml` hasn't fixed yet just reproduces
  the same `gather_facts` timeout, with no useful error pointing at the real cause.
- **`zabbix/zabbix_agent.yml` always comes last, and never does anything firewall-specific.**
  It installs/configures the agent package, files the PSK into KeePass, and registers (or
  confirms registration) via the Zabbix API — the exact same playbook used for any ordinary
  Linux host, not a firewall-only variant. Confirmed live: once routing was genuinely fixed,
  both `EXAFWLABD001` (newly registered, clean) and `EXAFWLFAL001` (already registered by
  hand the night before, PSK re-synced from disk) completed with `failed=0` and no API error —
  the PSK itself was never the problem; the connection was.

### A fresh firewall's `tools.yml` apt install fails with "Failed to update apt cache" — wrong gateway, not DNS

Confirmed live, 2026-11-19, `EXAFWLMCR001`: `tools.yml`'s "Install common packages" task
failed with a generic `Failed to update apt cache after 5 retries` and no further detail.
First guess (resetting `/etc/resolv.conf`) was wrong and didn't fix it — the real cause,
found by pulling `ip route`/`cat /etc/resolv.conf`/a direct ping to `9.9.9.9` off the box
itself, was the WAN/provisioning interface's **default route pointing at the wrong
address**: `192.168.139.253` instead of the real gateway, `192.168.139.254`.

`192.168.139.253` is VRK's `FW` column in `sites.csv` (the vRACK firewall's own address on
that subnet) — not a router, so nothing off-subnet is reachable through it. `192.168.139.8`
(local DNS, same subnet) answered fine the whole time, which is what made this look like a
DNS problem at first; `9.9.9.9` (needs to actually leave the subnet) came back "host
unreachable", which is the real tell. `192.168.139.254` is VRK's actual `Gateway` column —
same value `firewallme.sh` already hardcodes as `WAN_STATIC_GW` and `menu.ipxe` labels
"gateway .254" — so this was always the one correct answer, just not what this specific
box's WAN NIC had been given.

Fix (single line, run from the control node, substitute hostname/IP/interface as needed):

```bash
ansible -i "EXAFWLMCR001," -e ansible_host=192.168.139.161 EXAFWLMCR001 -m ansible.builtin.shell -a 'CONN=$(nmcli -t -f GENERAL.CONNECTION device show ens18 | cut -d: -f2); nmcli connection modify "$CONN" ipv4.gateway 192.168.139.254; nmcli connection up "$CONN"; ip route replace default via 192.168.139.254 dev ens18' --ask-pass --become
```

This both fixes the live route immediately and corrects the persistent NetworkManager
profile (`nmcli connection modify`), so it survives a reboot — not just a same-session
patch. Re-run `tools.yml` straight after.

### Quick reference — the same four commands the control node's own MOTD shows

`/etc/update-motd.d/10-examplemusic` (written by `bootstrap/web/provision/ansibleme.sh`,
shown on every login to the control node) carries a short "Quick reference" block with
the handful of commands used often enough to be worth seeing without digging through
this guide. As of `ansibleme.sh` v1.43.1 (2026-11-05), that block is:

```bash
# Onboard PVE     : ansible-playbook playbooks/proxmox/site.yml -i /home/ansible/ansible/configs/inventory --user=root -k
# Onboard FWL     : ansible-playbook playbooks/firewallme/playbooks/90-firewall.yml -e target=<hostname> --ask-vault-pass --limit=<hostname>
# Onboard Windows : ansible-playbook playbooks/windows_bootstrap/site.yml -e target=<hostname> --limit <hostname> --ask-vault-pass
# Linux tools     : ansible-playbook playbooks/linux/tools.yml --limit <hostname> --ask-vault-pass
# Zabbix agent    : ansible-playbook playbooks/zabbix/zabbix_agent.yml --limit <hostname> --ask-vault-pass
# Ping all        : ansible all -i /home/ansible/ansible/configs/inventory -m ping
# Templates       : ansible-playbook /home/ansible/ansible/playbooks/proxmox/cloud_templates.yml
```

Three of these (`linux/tools.yml`, `90-firewall.yml`, `zabbix_agent.yml`) are the exact
same three commands from "Order of operations" just above — the MOTD's version is the
same invocation, just without the ordering narrative, since that's a banner, not a
tutorial. The one genuinely new here is **Onboard Windows**:

```bash
ansible-playbook -i configs/inventory playbooks/windows_bootstrap/site.yml \
  -e target=<hostname> --limit <hostname> --ask-vault-pass
```

This is the **Day 2, already-onboarded** form (see that section, above) — a real,
resolvable hostname already in inventory, not a bare DHCP IP. For a brand-new Windows
box that doesn't have a working `ansible` key yet, the real command needs the two-`-i`
comma form instead (`-i "<ip>,"` ahead of `-i configs/inventory`, plus
`-e target_hosts=<ip>` not `-e target=`) — see "Windows First-Boot to Domain-Joined"
above for why the comma is load-bearing there, not cosmetic. `-e target=` **and**
`--limit` both carry the hostname on purpose, not redundantly — the same
belt-and-suspenders pattern `90-firewall.yml`'s own quick-reference line above already
uses, and for the same reason: `site.yml`'s own 2026-09-19 incident (a play silently
running against `hosts: all`, the entire estate, because `target` was never actually
set) is exactly the failure mode naming the host twice protects against.

### WireGuard duplicate peer cleanup — preview, then apply

`dedupe-wg-peers.yml` always previews first and never writes until told to — worth seeing the
real two-step shape in full rather than just described. Preview (safe to run any time, never
writes):

```bash
ansible-playbook -i configs/inventory playbooks/firewallme/playbooks/dedupe-wg-peers.yml \
  -e target=EXAFWLCLD001 --ask-vault-pass
```

Real captured output, live against `EXAFWLCLD001`, 2026-10-04 — three unmanaged duplicate
peer blocks found (`FAL`, `ODE`, `LIV`), nothing written:

```text
[+]   EXAFWLCLD001      -- would remove: ## FAL (yxYnCsZwxDmv6WrduGTC7pnW3sUxob1GGYpttPfGbmk=) --
                        ## FAL
                        [Peer]
                        PublicKey = yxYnCsZwxDmv6WrduGTC7pnW3sUxob1GGYpttPfGbmk=
                        Endpoint = 192.168.139.76:51820
                        AllowedIPs = 10.0.76.0/24, 192.168.76.0/24
                        PersistentKeepalive = 25
                        -- end --
                        [... ODE, LIV follow the same shape ...]
                        DEDUPE_COUNT=3 (check mode, nothing written)
[+]   EXAFWLCLD001      EXAFWLCLD001: duplicate(s) found above. Re-run with -e apply=true to remove them.
```

Applying needs the same `-e apply=true` plus typing `CONFIRM` at the prompt — the gate the
preview run's own `FAIL — confirmation not given` task enforces whenever `apply=true` is
passed without it:

```bash
ansible-playbook -i configs/inventory playbooks/firewallme/playbooks/dedupe-wg-peers.yml \
  -e target=EXAFWLCLD001 -e apply=true --ask-vault-pass
```

```text
[[dedupe-wg-peers] Confirm before applying]

── EXAFWLCLD001: duplicate peer block(s) found, shown above ──
Only the plain, unmarked block(s) listed above will be removed. Every
"# BEGIN/END ANSIBLE MANAGED BLOCK" section is left completely untouched.
A timestamped-by-content backup is written to wg0.conf.bak-dedupe first.

Type CONFIRM to remove them now, or Ctrl+C to abort.
: CONFIRM
```

Confirmed live: the three duplicates were removed, a timestamped `wg0.conf.bak-dedupe` backup
written first, WireGuard re-synced from the cleaned file with no restart/downtime, and the
post-cleanup `wg show` output confirmed every remaining peer — including `FAL`/`ODE`/`LIV`
themselves, now present only once each via their real managed block — still handshaking
correctly (`ok=14 changed=2 skipped=6 failed=0`).

### Hub AllowedIPs self-heal — preview, then apply

`heal-hub-allowedips.yml` exists for exactly the symptom `INC-2026-10-30-WG-ALLOWEDIPS`
(`docs/INCIDENT-LOG.md`) describes: a spoke firewall unreachable from the estate's own
network despite its WireGuard tunnel showing healthy, because the hub's own per-spoke
`AllowedIPs` never included that spoke's own WAN address. That incident's code fix only
takes effect the next time a spoke successfully re-registers itself against the hub —
a spoke that can't currently reach the hub at all (the exact trigger for building this,
`EXAFWLLIV001` turning up unreachable from `EXAANSCLD001`, 2026-11-05) has no way to
benefit from it. This playbook reconciles every already-registered spoke from the hub
side alone — no access to any spoke needed — by reading sites.csv for the two pieces of
each spoke's `AllowedIPs` that are pure site-octet conventions (LAN subnet, WAN address),
checking whether the WAN address is already present, and appending it if not. It
deliberately does **not** touch the tunnel IP, which has a real override history and
isn't safely re-derivable the same way — see the playbook's own header comment for why.

Same preview-then-apply shape as `dedupe-wg-peers.yml` above. Preview (safe to run any
time, never writes):

```bash
ansible-playbook -i configs/inventory playbooks/firewallme/playbooks/heal-hub-allowedips.yml \
  -e target=EXAFWLCLD001 --ask-vault-pass
```

Real captured output, live against `EXAFWLCLD001`, 2026-11-05 — confirmed the gap was
estate-wide, not just the one spoke that happened to surface it: eight spokes
(`BRT`/`AMS`/`ODE`/`LAX`/`BRK`/`LIV`/`GOT`/`DET`) were still missing their own WAN
address; only `FAL` and `ABD` already had it, matching `INC-2026-10-30-WG-ALLOWEDIPS`'s
own account that those were the only two ever fixed at the time:

```text
-- BRT: AllowedIPs missing its own WAN address --
   current : 10.0.169.1/32, 192.168.169.0/24
   corrected: 10.0.169.1/32, 192.168.169.0/24, 192.168.139.169/32
[... AMS, ODE, LAX, BRK, LIV, GOT, DET follow the same shape ...]
HEAL_COUNT=8 (check mode, nothing written)
```

Applying needs the same `-e apply=true` plus typing `CONFIRM`:

```bash
ansible-playbook -i configs/inventory playbooks/firewallme/playbooks/heal-hub-allowedips.yml \
  -e target=EXAFWLCLD001 -e apply=true --ask-vault-pass
```

Confirmed live: all eight corrected, a timestamped `wg0.conf.bak-heal-allowedips` backup
written first, WireGuard re-synced from the corrected file with no restart/downtime
(`wg syncconf`, not a separately-maintained `wg set` — the exact "two places must match"
bug `INC-2026-10-30-WG-ALLOWEDIPS`'s own follow-up found, deliberately not repeated
here), and the post-fix `wg show wg0 allowed-ips` output confirmed every peer, including
all eight just-fixed ones, now carrying its own WAN address (`ok=16 changed=2 skipped=6
failed=0`).

**One genuine bug found by this same first live run, fixed the same day**: the playbook
failed outright the very first time — `'sites_csv_path' is undefined`. That variable
only has a default in `roles/firewall/defaults/main.yml`, which only loads when a play
actually includes that role; this is a standalone play with no `roles:` to inherit it
from. `add-wg-spoke.yml` hit this exact same issue back on 2026-07-16 and fixed it by
restating the default locally in its own `vars:` block — worth knowing if a new
standalone playbook in this family ever references a bare role-default variable name
without checking whether an existing sibling playbook already had to solve the same
problem.

### Spoke unreachable, AllowedIPs already correct — check for the missing CLD-LAN route

A second, distinct cause of "spoke unreachable from `EXAANSCLD001`" surfaced 2026-11-05
on `EXAFWLFAL001`/`EXAFWLMCR001`/`EXAFWLLND001` even after the hub's `AllowedIPs` was
confirmed correct and the PresharedKey confirmed matching on both ends: **asymmetric
routing**, not WireGuard at all. `192.168.69.0/24` is CLD's own LAN (where
`EXAANSCLD001` lives, at `.9`); `192.168.139.0/24` is VRK's subnet, which is *also* used
estate-wide as every firewall's WAN/provisioning range (`fw_wan_static_gw`,
`192.168.139.254`, is the shared gateway every static-WAN firewall points at). That
shared gateway has no route back to `192.168.69.0/24` — so a spoke's reply to anything
originating from `EXAANSCLD001` goes out via `.254` and vanishes, even though the
spoke's own WireGuard/SSH stack is completely healthy.

This exact symptom, for `EXAFWLABD001`/`EXAFWLFAL001` specifically, was already found
and fixed in code on 2026-10-30 (`roles/firewall/tasks/06_network_manager.yml`'s own
changelog, `00_preflight_1_derive.yml`'s `fw_cld_vrk_ip`, `wan.nmconnection.j2`'s
`route1=` line) — `wan.nmconnection.j2` now adds a static route to CLD's LAN via
`fw_cld_vrk_ip` (CLD's own WAN address, `192.168.139.69`, not the generic shared
gateway) for every non-CLD firewall. Same bug class as the `AllowedIPs` gap above: fixed
in the template, but only takes effect the next time that specific box completes a real
Ansible run — a box that's *currently* unreachable because the route is missing has no
way to pick up its own fix, the same chicken-and-egg problem `heal-hub-allowedips.yml`
exists for.

**Check first** (from anywhere that can already reach the box — the box's own console,
or a host on the flat VRK network):

```bash
ip route show | grep 192.168.69
```

Nothing printed means the route genuinely is missing. **Path of last resort** to break
the chicken-and-egg: add the route manually, once, via whatever out-of-band access
already works (SSH from a box on the flat VRK network, console, or — when the box isn't
SSH-reachable from anywhere convenient but its VM is hosted locally on its own Proxmox
node — `qm guest exec` through the QEMU guest agent, bypassing the network path
entirely):

```bash
sudo nmcli connection modify wan +ipv4.routes "192.168.69.0/24 192.168.139.69"
sudo nmcli device reapply ens18
```

Via `qm guest exec` from that VM's own Proxmox host (guest-exec is async — it hands back
a PID, not output, so a follow-up `exec-status` call is needed to see the result; it
also runs as root in the guest by default, so drop `sudo`; wrap in `/bin/sh -c` since
guest-exec doesn't go through a shell on its own):

```bash
qm list | grep -i fal                      # find the VMID
qm guest exec <VMID> --timeout 30 -- /bin/sh -c \
  'nmcli connection modify wan +ipv4.routes "192.168.69.0/24 192.168.139.69" ; nmcli device reapply ens18'
qm guest exec-status <VMID> <PID>           # PID from the previous call's {"pid": ...}
```

This only restores *this one box's* route — it doesn't touch `AllowedIPs`, the hub, or
any other spoke. Once `EXAANSCLD001` can reach the box again, a completely normal
`ansible-playbook playbooks/linux/tools.yml --limit <host> --ask-vault-pass` (or a full
`90-firewall.yml` re-run) persists the fix properly through the real template — no new
Ansible code needed, since the template already has it; the manual command is purely to
unblock reachability so the existing self-heal path can take over.

**Minimal install, no NetworkManager at all** — confirmed live on `EXAFWLLIV001`,
2026-11-20, after Robert fully wiped and rebuilt that VM as a bare Debian Trixie install
(no `nmcli`, nothing but the base system). Same root cause, same fix, just via `iproute2`
directly instead of `nmcli` since there's no NetworkManager to ask:

```bash
sudo ip route add 192.168.69.0/24 via 192.168.139.69 dev ens18
```

Confirmed the diagnosis first rather than assuming it, since this box's history made the
earlier `nftables`/WireGuard theories genuinely plausible before being ruled out one by
one: `ip route get 192.168.69.9` from `EXAFWLLIV001` itself showed the reply would go out
via `192.168.139.254` (the shared VRK gateway, no route back to CLD's LAN) — not via
`192.168.139.69` (`EXAFWLCLD001`, which does have one) — exactly this bug, not nftables
(there wasn't any — minimal install, nothing had run yet) and not WireGuard (no peer
existed yet either). This doesn't survive a reboot (no persistent NM profile to hold it),
but it doesn't need to — it's purely to let `EXAANSCLD001` in once so a real Ansible run
can lay down the persistent config properly. See also
`docs/wireguard/Troubleshooting-fwl-post-v2v.md` Step 8 for the same fix written up as a
standalone diagnostic procedure.

> **2026-12-03**: `playbooks/ssh_preflight_with_fallback.yml` (imported by both
> `linux/tools.yml` and `firewallme/playbooks/90-firewall.yml`) now prints a yellow NOTE,
> firewalls only, pointing back at this section and at Step 8 above, the moment its
> WAN-IP fallback candidate also times out — the exact symptom of this bug. It's a hint
> only, not an auto-fix; this section and Step 8 remain the actual procedure.

### Windows bootstrap — re-running to confirm a fix actually held

> **Correction, 2026-09-21**: this section previously showed `windows_dc/site.yml
> --skip-tags bootstrap`/without it as the relevant re-run, implying `windows_dc/site.yml`
> chains a `bootstrap` tag from `windows_bootstrap`. It doesn't, and never has —
> `windows_dc/site.yml` only ever imports its own five DC-specific plays (see
> [Section 4](#4-exadcscld001--the-first-domain-controller-forest-root) above, and
> `windows_dc/README.md`'s matching correction the same day). The `[B0]` failsafe described
> below lives in `windows_bootstrap/00-preflight.yml`, under the `bootstrap` tag that
> actually exists there — so the re-run that exercises it is a re-run of
> `windows_bootstrap/site.yml`, not `windows_dc/site.yml`.

```bash
ansible-playbook -i configs/inventory playbooks/windows_bootstrap/site.yml \
  -e target_hosts=EXADCSCLD001 --limit EXADCSCLD001
```

Worth knowing *why* re-running the full chain (not narrowing to specific tags) matters here:
`windows_bootstrap`'s `00-preflight.yml` carries a failsafe (`[B0]`) for a recurring,
never-fully-explained bug where a Windows box ends up with `DefaultShell=pwsh.exe` set, which
breaks every module-based Ansible connection outright (`pwsh -SSHServerMode` doesn't parse
Ansible's `-EncodedCommand` invocation the way PowerShell 5.1 does). B0 lives in the
`bootstrap` tag, on by default — skip it (`--skip-tags bootstrap`), and a box already in that
broken state has nothing left to rescue it.

B0 itself had a real bug of its own for weeks: a `delegate_to: localhost` task doesn't reset
`ansible_shell_type` back to local just because `ansible_connection: local` is set alongside
it — the play's own Windows-target value leaked through, so B0's actual `ssh ... reg delete
DefaultShell` command never executed at all, silently swallowed by its own `failed_when:
false`. Fixed 2026-07-28. **Confirmed live for the first time 2026-08-01**: a real DC hit the
broken `DefaultShell` state, this stage caught it and corrected it, and a second run
afterward connected and completed cleanly — proof the fix holds, not just that the bug it
used to have is gone.

### Picking up just the PS7 profile fix — `--tags ps7_setup`

Re-running the whole `windows_bootstrap/site.yml` chain above is correct, but heavier than
necessary when the only thing that changed is Stage 22's PS7 profile content itself (e.g. the
Solarized Parameter/Operator colour fix, 2026-10-03) and the box is otherwise already
correctly built. `ps7_setup.yml` carries its own `ps7_setup` tag for exactly this case:

```bash
ansible-playbook -i configs/inventory playbooks/windows_bootstrap/site.yml \
  -e target=EXADCSGOT001 --limit EXADCSGOT001 --tags ps7_setup --ask-vault-pass
```

Always pass `-e target=<hostname>` explicitly, even for a tag-scoped run — the play's own
`hosts:` line has no fallback other than `all`, and `ps7_setup.yml`'s own in-file `Usage:`
comment is missing this, which would run against every Windows host in inventory if copied
literally.

**Live-confirmed in this exact tag-scoped form**, 2026-10-04, against `EXADCSGOT001`: before
this command could be trusted, `ansible-playbook ... --list-tasks --tags ps7_setup` was used
first to prove `[Finish] Write nodeinfo.json` actually appears under this tag (it originally
didn't — see "Targeted Runs" below for why). The real run afterward showed `last_ansible_run`
move to today's date and the new `last_ansible_play` field read back as
`"windows_bootstrap/site.yml"`, with `bootstrapped_at`/`bootstrapped_by` correctly unchanged.

### Full BIND9 rebuild — `EXADNSVRK001`

```bash
ansible-playbook -i configs/inventory playbooks/bind9/bind9-dns.yml
```

No tags at all — every play in the file runs, base install/config included, not just zone
generation. This is the one to reach for after adding real `devices.csv` rows that need to
show up in DNS (as opposed to a routine refresh of already-correct zone content, which only
needs `--tags zones-full,reload`).

**The trap this file's own header warns about, hit for real this session**: an earlier,
narrower run used `--tags zones,reload` — `zones` (Play 1) is superseded by `zones-full`
(Play 2) and only ever regenerates zones from its own old, hardcoded `SUFFIX_MAP`. It never
reads `devices.csv` at all, so two freshly-added devices (`EXAPVEVRK001`, `EXABMCVRK001`)
sat correctly in the repo's generated data but never made it into the live zone — `host
exapvevrk001 192.168.139.8` kept returning `NXDOMAIN` until the full, untagged run above
actually ran `zones-full`.

Real captured output from that run, confirming success:

```text
[+]   EXADNSVRK001      ════════════════════════════════════════════════════════════════
                        BIND9 DNS SETUP COMPLETE — EXADNSVRK001
                      ════════════════════════════════════════════════════════════════
                        Zone        : jukebox.internal
                        DNS IP      : 192.168.139.8 (active)
                        Self-test   : forward + PTR lookups both passed
                      ════════════════════════════════════════════════════════════════
```

```bash
$ host exapvevrk001 192.168.139.8
exapvevrk001.jukebox.internal has address 192.168.139.5
```

### PVE scripts + systemd units only, no access/network/cluster changes — `--tags scripts,systemd_units`

`proxmox/site.yml` splits its stages with one tag per numbered file (see the file's own
header: `preflight, packages, ansible_access, example_music, pools, vmbr1, vrk_route,
scripts, virt_tools, proxmorph, systemd_units`) — so a request to only refresh the
maintenance/backup/snapshot scripts (`40-scripts.yml`) and their systemd units
(`50-systemd-units.yml`) on an already-onboarded node, with nothing touching packages,
access, pools, bridges, routes, or Proxmox's own UI theming, is a plain `--tags` scope:

```bash
ansible-playbook -i configs/inventory playbooks/proxmox/site.yml \
  -e target=<hostname> \
  -e pve_force_full_onboard=true \
  --tags scripts,systemd_units
```

`-e pve_force_full_onboard=true` matters here even though it looks like it shouldn't be
needed for a narrow run: `50-systemd-units.yml`'s real deployment tasks (unit file copy,
`daemon-reload`, timer enable+start, the Zabbix NIC-guard drop-in + agent restart) are all
gated behind `pve_run_full_onboard`, a fact only `00-preflight.yml`'s onboarded-check task
sets — and that task is tagged `preflight` only, not `preflight, always`, so this
`--tags` filter skips it entirely. Every gated task's own `when:` falls back to
`pve_run_full_onboard | default(true) | bool`, so the deployment would actually still
happen even without the flag — but that's an undefined-variable default quietly doing the
work, not something to rely on deliberately. Passing the flag explicitly keeps the run
auditable, matching this repo's established `bootstrap_force`/`pve_force_full_onboard`/
`ssh_key_preflight_skip` convention of a real flag over an implicit side-effect.

`40-scripts.yml` carries no such gate at all (site.yml's own header lists it as
"always") — it runs in full under this `--tags` scope regardless of the flag.

One real, expected effect of including `systemd_units`: the Zabbix NIC-guard drop-in
deploy task notifies a handler that restarts `zabbix-agent` — a brief blip, not something
this scoping introduces that a full run wouldn't also do.

This presumes `<hostname>` is already a real `pvenodes` inventory member (a normal
already-onboarded node) — the one `preflight`-only task this skips also does the
`add_host`-into-`pvenodes` registration a from-scratch bare-IP run needs for
`group_vars/pvenodes/` to resolve at all. Not relevant for an already-inventoried host,
but worth checking first if the target is a genuinely fresh, not-yet-inventoried box.

Worth a `--check --diff` first to see what it would touch before committing:

```bash
ansible-playbook -i configs/inventory playbooks/proxmox/site.yml \
  -e target=<hostname> \
  -e pve_force_full_onboard=true \
  --tags scripts,systemd_units \
  --check --diff
```

---

## Targeted Runs — Reapplying One Specific Fix Without a Full Rebuild

The same shape of problem keeps recurring: something specific breaks, or gets fixed in the
repo, on an already-built host — and re-running the entire chain is both unnecessary and
slower than it needs to be. Both examples below are real, live-confirmed fixes from
2026-10-04, and both follow the same two-step discipline — worth treating as the standard
pattern for any future "just fix this one thing" situation, not just these two:

1. **Verify first, for free, with `--list-tasks`** — before running anything live, confirm
   the exact task you care about actually appears under the tag combination you're about to
   use. This touches no real host:
   ```bash
   ansible-playbook -i configs/inventory <playbook> --list-tasks --tags <tag>
   ```
   This is how the nodeinfo bug below was actually proven, not guessed — `[Finish] Write
   nodeinfo.json` was confirmed *missing* from this output under `--tags ps7_setup` before
   the fix, then confirmed *present* after it.
2. **Watch for tags that don't do what the name suggests** — a task can carry more tags than
   the one you asked for, and Ansible's special `never` tag only blocks an *untagged* run, not
   one where you explicitly named one of that task's other tags. Always re-run `--list-tasks`
   with your real intended `--tags`/`--skip-tags` combination before trusting it, not just the
   single tag you think is relevant.

### PS7 profile fix only — `--tags ps7_setup`

See "Picking up just the PS7 profile fix" above, under Real-World Invocations — the full
write-up, including the live confirmation and the `-e target=` gotcha in `ps7_setup.yml`'s own
`Usage:` comment, lives there.

### PuTTY Default Settings fix only — `--tags choco_packages --skip-tags choco_upgrade`

`putty.install` lives in `40-choco-packages.yml`'s `choco_packages_common` list, so every
target node gets its own local PuTTY — and the `[PuTTY] Deploy full Default Settings
template` task that fixes its Courier-New-by-default font gap (same root cause as
`bootstrap/Setup-Workstation.ps1`'s `Set-PuttyDefaults` for operator workstations — see
`docs/solarized-dark-terminal-setup.md`'s "PuTTY / PuTTY-ND" section for the full writeup)
lives in the same play, tagged `choco_packages`:

```bash
ansible-playbook -i configs/inventory playbooks/windows_bootstrap/site.yml \
  -e target=EXADCSGOT001 --limit EXADCSGOT001 --tags choco_packages --skip-tags choco_upgrade --ask-vault-pass
```

**The `--skip-tags choco_upgrade` is not optional.** `--tags choco_packages` alone also
matches "Upgrade all Chocolatey packages" — that task carries `[choco_packages,
choco_upgrade, never]`, and `never` only skips it on a plain, untagged run; explicitly
requesting `choco_packages` matches it too, which would upgrade every installed package on
the box, a much bigger and riskier operation than intended. Confirmed via `--list-tasks`
before ever advising this command live — with the plain tag it's in the list, with
`--skip-tags choco_upgrade` added it drops out and only the PuTTY task (plus the already-
idempotent package-presence checks) remains.

**The task itself was corrected the same day, after an initial version looked
live-confirmed but wasn't.** First version set just 4 named registry values (`Font`,
`FontHeight`, `TerminalType`, `BlinkCur`) via `win_regedit`, and a run against
`EXADCSGOT001` showed exactly those 4 values correctly set via `reg query ... /s` — looked
like full proof. It wasn't: PuTTY's `Default Settings` is a **complete session record**
(PuTTY's own GUI only ever writes complete ones, ~200 values), not a sparse overlay merged
with PuTTY's own defaults for anything missing — the 4-value key left `Font` genuinely
installed and even selectable by hand in PuTTY's own Font dialog, but silently unapplied to
a brand-new session, since real companion values (`FontCharSet`, `FontIsBold`,
`FontQuality`, `FontVTMode`) were entirely absent, not just defaulted. Caught only because
Robert actually opened a fresh PuTTY window and checked, rather than trusting the registry
read-back alone. Fixed by reproducing a genuinely working key by hand (PuTTY's own "Save"
from the Session dialog) and exporting it — that's the real source of truth now, committed
at `ansible/playbooks/windows_bootstrap/playbooks/files/putty_default_settings.reg`, and
the task does a full `reg import` of it instead of a 4-value reconstruction.

### Refreshing `/etc/example-music`'s CSVs/JSONs on the control node — `--tags example_music`

Our recurring one: after any change to `benarbejde/sites.csv`/`devices.csv`/
`address_policy.csv`/`role_codes.csv`/`ad_site_topology.csv`/`ad_hub_links.csv`/
`ad_forest.json`/`ad_groups.json`/`ad_users.json`/`ad_computers.json`,
`EXAANSCLD001`'s own deployed copies under `/etc/example-music/` need redeploying — this is
the actual *fix* for drift; `at_have_ryggen_fri/check_control_node_freshness.py` (the
2026-08-14 MOTD/systemd-timer reminder, wired into `linux/tools.yml`'s own
"Deploy common tools" play) only ever *detects* it, never corrects it. None of these 11
deploy tasks carried any tag at all before 2026-10-04, so the only way to refresh them was
running the whole "Deploy common tools" play — user accounts, package installs, SSH
hardening, dotfiles, all of it — just to re-copy a handful of files. Every one of them now
carries `example_music` (matching the tag already used for the same class of task in
`proxmox/playbooks/30-example-music.yml`):

```bash
ansible-playbook -i configs/inventory playbooks/linux/tools.yml \
  --tags example_music --limit EXAANSCLD001 --ask-vault-pass
```

`linux/tools.yml` scopes to one host via `--limit`, not `-e target=` — it targets
`groups['all']` by default (every Linux host), unlike the `target`/`target_hosts` pattern the
Windows families use. Deliberately excludes the nodeinfo.json block (independently correct
already — see the nodeinfo fix above) and the freshness-reminder MOTD/systemd-timer
deployment itself (one-time tooling setup, not something run often the way the data refresh
is) — confirmed via `--list-tasks --tags example_music` that only the 11 real deploy tasks
(plus the always-tagged nodeinfo refresh, harmlessly along for the ride) are in scope.

### Recognizing this when it bites you mid-run

`git pull` on the control node updates `benarbejde/sites.csv`/`devices.csv`/etc. in the
checkout — it does **not** touch `/etc/example-music/`'s deployed copies on that same
control node. Those are a separate step (the `--tags example_music` run above), so any
playbook that reads `/etc/example-music/sites.csv` via `delegate_to: localhost` can drift
silently for weeks after a `git pull`, then fail loudly the next time something actually
exercises the freshness gate. It looks like this (real failure, 2026-10-11, running
`bind9-dns.yml` against `EXADNSFRD001` — note the gate fires on the **control node**'s own
copy; the target host, `EXADNSFRD001`, was never the problem):

```
[*]   [example-music-gate] FAIL — missing or stale against benarbejde/
[✗]   EXADNSFRD001      sites.csv: /etc/example-music/sites.csv is stale on the control node, relative to
benarbejde/sites.csv in this checkout. Fix it:
  ansible-playbook playbooks/linux/tools.yml --limit EXAANSFRD001
Then re-run your original command against EXADNSFRD001.
```

The error message already tells you the fix — it's the same `--tags example_music` run
from the section above, just against whichever host is actually acting as your control
node (here `EXAANSFRD001`, not `EXAANSCLD001` — every site's own control node serves its
own `/etc/example-music/` copy):

```bash
ansible-playbook -i configs/inventory playbooks/linux/tools.yml \
  --tags example_music --limit EXAANSFRD001
```

Then re-run whatever you were originally trying to do. **Habit worth forming**: after any
`git pull` on a control node, if the pulled commits touched anything under `benarbejde/`,
run the `example_music` refresh there before doing anything else — don't wait for a gate
to fail first.

### Proxmox theme/sensor refresh only — `--tags proxmorph`

`proxmox/playbooks/46-proxmorph.yml` installs/refreshes ProxMorph's PVE web-UI themes and
optional hardware-sensor monitoring (see its own header). It's always-on in the full chain,
but reaching for the whole `proxmox/site.yml` just to pick up a new theme release is more
than you need — and against a **production hypervisor with live VMs** (the real case this
was asked for, `EXAPVEVRK001`), it's worth scoping down deliberately rather than running
every stage:

```bash
cd ansible
ansible-playbook -i configs/inventory playbooks/proxmox/site.yml --tags proxmorph -e target=EXAPVEVRK001
```

Why this is safe to run against an already-onboarded, live node, checked stage-by-stage
before advising it rather than assumed:

- `00-preflight.yml` detects the node is already onboarded (`/etc/example-music/nodeinfo.json`
  exists) and sets `pve_run_full_onboard: false` — this is what keeps the two genuinely
  live-state-touching stages (`20-ansible-access.yml`, `50-systemd-units.yml`) gated off by
  default. Neither carries the `proxmorph` tag anyway, so `--tags proxmorph` alone wouldn't
  reach them even without the gate — the gate matters for a full, untagged `site.yml` run.
- `46-proxmorph.yml` itself never touches VM configuration, qemu, pve-cluster, or corosync.
  Its upstream `install.sh` (fetched fresh from the project's `main` branch every run, by this
  repo's own deliberate design — see the file's header) only ever restarts **`pveproxy`**, the
  web-UI/API daemon, backgrounded (`nohup systemctl restart pveproxy &`) — confirmed by
  fetching and reading the real script rather than trusting an old changelog note about a
  different code path. A `pveproxy` restart briefly interrupts web-UI/API sessions, nothing
  running under `qemu`/`pvedaemon`.
- Its one `Nodes.pm` Perl patch (for the optional sensor-monitoring API hook) takes its own
  backup first (`/root/.proxmorph-backup/`) with a documented rollback
  (`apt-get reinstall proxmox-widget-toolkit`) if the patch fails.

**Live-confirmed**, 2026-10-10, against `EXAPVEVRK001`: ran clean, refreshed only the
proxmorph stage, nothing else on the box was touched.

---

## Understanding an Ansible Playbook Command

The following command was executed:

```text
ansible@exadnsvrk001[~/ansible]$ ansible-playbook -i /home/ansible/ansible/configs/inventory --limit ansiblehosts --check --diff --step playbooks/linux/tools.yml
```

Breaking this down:

| Option | Purpose |
|--------|---------|
| `ansible-playbook` | Executes a playbook |
| `-i` | Specifies the inventory — must be a path *containing* `group_vars`/`host_vars` for those to be picked up (see above) |
| `--limit ansiblehosts` | Restricts execution to hosts in the `ansiblehosts` group |
| `--check` | Dry-run mode |
| `--diff` | Show changes that would occur |
| `--step` | Prompt before every task |
| `playbooks/linux/tools.yml` | Playbook being executed |

---

## Example Playbook Execution

The following output was captured exactly during execution:

```text
ansible@exadnsvrk001[~/ansible]$ ansible-playbook -i /home/ansible/ansible/configs/inventory --limit ansiblehosts --check --diff --step playbooks/linux/tools.yml
[WARNING]: Deprecation warnings can be disabled by setting `deprecation_warnings=False` in ansible.cfg.
[DEPRECATION WARNING]: community.general.yaml has been deprecated. The plugin has been superseded by the the option `result_format=yaml` in callback plugin ansible.builtin.default from ansible-core 2.13 onwards. This feature will be removed from collection 'community.general' version 12.0.0.

PLAY [Deploy common tools] *************************************************************************************************************************************************
Perform task: TASK: Gathering Facts (N)o/(y)es/(c)ontinue: y

Perform task: TASK: Gathering Facts (N)o/(y)es/(c)ontinue: *****************************************************************************************************************

TASK [Gathering Facts] *****************************************************************************************************************************************************
ok: [192.168.139.8]
Perform task: TASK: Install common packages (N)o/(y)es/(c)ontinue: y

Perform task: TASK: Install common packages (N)o/(y)es/(c)ontinue: *********************************************************************************************************

TASK [Install common packages] *********************************************************************************************************************************************
The following additional packages will be installed:
  libblas3 liblinear4 liblua5.4-0 nmap-common
Suggested packages:
  liblinear-tools liblinear-dev ncat ndiff zenmap
The following NEW packages will be installed:
  libblas3 liblinear4 liblua5.4-0 nmap nmap-common
0 upgraded, 5 newly installed, 0 to remove and 0 not upgraded.
changed: [192.168.139.8]
Perform task: TASK: Set default shell to zsh for ansible user (N)o/(y)es/(c)ontinue: y

Perform task: TASK: Set default shell to zsh for ansible user (N)o/(y)es/(c)ontinue: ***************************************************************************************

TASK [Set default shell to zsh for ansible user] ***************************************************************************************************************************
changed: [192.168.139.8]

PLAY RECAP *****************************************************************************************************************************************************************
192.168.139.8             : ok=3    changed=2    unreachable=0    failed=0    skipped=0    rescued=0    ignored=0
```

---

## Understanding the Output

The play begins with:

```text
PLAY [Deploy common tools]
```

This indicates that Ansible has started executing a play called `Deploy common tools`.

The first task:

```text
TASK [Gathering Facts]
ok: [192.168.139.8]
```

collects information about the remote host including operating system, hostname, network interfaces, CPU information, and memory information.

The following line:

```text
changed: [192.168.139.8]
```

does **not** indicate an error. It indicates that Ansible believes a change would be required. Because this run used `--check`, the changes were simulated rather than executed.

---

## Idempotency — Why Re-running a Playbook Is Safe

A playbook is **idempotent** when running it twice produces the same end state as running
it once — the second run reports `ok` (nothing to do) for anything the first run already
handled, rather than erroring or re-doing work. This isn't automatic; Ansible modules are
generally written to check state before changing it, but a playbook can still break
idempotency if it's written carelessly (e.g. a `command:` task that isn't itself
idempotent, or `hosts:` that resolves inconsistently between runs).

**Superseded, 2026-09-19 — the account that used to be here was wrong.** This section
previously described a 2026-07-09 audit finding that only `10-rename.yml` and
`40-choco-packages.yml` used the longer `hosts: "{{ target_hosts | default(target |
default('all')) }}"` form, while every other play used the shorter `hosts: "{{ target |
default('all') }}"`, and that the fix was making them consistent. A live incident on
2026-09-19 found the *opposite* state in the real, committed files: `00-preflight.yml` was
the only file using the longer form, and all 19 numbered plays (`10-rename.yml` through
`85-finish.yml`) used the shorter one — either the 2026-07-09 fix was never actually applied
to these files, or it was applied and silently lost in the 2026-07-06 standalone-play
extraction. Whichever it was, the lesson from that old entry ("make the `hosts:` line
consistent") was directionally right but the doc calling it done was wrong for over two
months. Replaced with what actually happened, because it's a better and more serious
worked example anyway:

**The real incident.** `site.yml`'s own header has always documented `-e target_hosts=<ip>`
as the correct way to scope a run to one host. `00-preflight.yml` — the first play in the
chain — correctly checks `target_hosts` first. Every other play in the chain, all 19 of
them, only checked a variable called `target`, which is **never set anywhere** in this
whole chain (not by `set_fact`, not by `add_host`, nothing). Running `site.yml` exactly as
documented (`-e target_hosts=<ip>`) therefore ran `00-preflight.yml` correctly against just
the one target host, then silently ran *every subsequent play* against `hosts: all` — the
entire estate, every OS and role, not just Windows nodes. Real captured output from the run
that caught this, building `EXADCSFRD001`:

```text
── Windows — Locale and timezone
[*] 10:19:02  Include locale and timezone tasks
[+]   172.16.124.140    no change
[+]   EXADCSFRD001      no change
[+]   EXARUDCLD001      no change
[+]   EXAANSCLD001      no change
[+]   EXASLTCLD001      no change
[+]   EXARMMCLD001      no change
   ...(every other host in the estate follows, well over 200 lines)...
ERROR! couldn't resolve module/action 'ansible.windows.win_timezone'.
```

That error is what actually stopped the run — a genuinely unrelated bug (`ansible.windows`
2.5.0 predates the version `win_timezone` was promoted into that collection at, 2.6.0) —
not anything that noticed the targeting was wrong. Had that module resolved cleanly, the
*next* play (`20-registry.yml`, registry hardening) would have executed for real against
every Windows host already in the estate. **The failure that saved this run had nothing to
do with the bug that made it dangerous** — worth sitting with, because it means a clean,
successful-looking run is not proof the targeting was correct; only reading what hosts a
play actually lists itself against is.

Fixed by making every play consistently check `"{{ target_hosts | default(target |
default('all')) }}"`, matching `00-preflight.yml`'s own already-correct pattern — the
90-firewall.yml gap. Finding it required actually reading the per-host list a running play
printed, not just trusting that a `--limit`/`-e` flag on the command line was doing what its
own name suggested.

**Practical takeaway, sharper than before:** a playbook's own header documentation being
correct does not mean the code inside actually reads the variable that documentation
promises. If a chained, multi-play run ever shows more hosts scrolling past than you expect
— even if every line says `no change` — stop and check each play's actual `hosts:` line
before assuming the scoping is fine. "It didn't do anything to those hosts" is not the same
guarantee as "it didn't touch those hosts at all."

**Practical takeaway for a beginner:** it's always safe, and a good habit, to re-run a
playbook you've already run — a healthy chain converges to the same state regardless of
starting point, and a play reporting a change on a run where you expected none is a signal
worth investigating, not ignoring.

---

## Renumbering / Reworking Live Conventions

Idempotency (above) covers re-running a playbook with the **same** inputs. This section
covers a different, riskier case: changing what the **default** or convention itself is —
renumbering a scheme, renaming a role, moving a value from one file to another. The moment
you change a default in code, you've created a split: every *new* thing built from that
point on gets the new value, but everything already built and running still has the old one,
until someone deliberately goes and migrates it. Code and live reality now disagree, and
they'll keep disagreeing until you close the gap on purpose. This is a distinct category of
change from ordinary feature work, and it deserves its own checklist — this section is that
checklist, kept general on purpose, because WireGuard tunnel addressing won't be the last
thing in this estate that needs renumbering or reworking.

### The checklist

1. **Find every place the old value is hardcoded or defaulted — not just the "obvious" file.**
   Grep the whole repo, not just the Ansible role you're thinking about. This estate has more
   than one implementation of some things: an Ansible role *and* a break-glass script that
   predates it and still gets used (`firewallme.sh`, `bindme.sh`, `rudderme.sh`, `ansibleme.sh`
   — see the top-level `README.md`'s bootstrap section for why they're kept). If the Ansible
   default changes and the break-glass script's matching default doesn't, the next person who
   reaches for the break-glass path (by design, exactly when Ansible *can't* help) builds
   something inconsistent with everything Ansible now expects.

2. **Don't trust a grep match at face value — read what the surrounding code actually does.**
   A literal string match for the old value can turn up something that looks related but
   isn't. (Real example, immediately below: `firewallme.sh` had *two* things containing
   `.2` near WireGuard — only one of them was the convention being changed.) Skimming the
   surrounding logic before editing is not optional here; a wrong edit in this category
   doesn't fail loudly, it silently reworks the wrong thing.

3. **Change every default together, in one commit.** A partial change — spoke default
   updated, but the hub-side registration default left on the old value — doesn't fail
   loudly. It creates a mismatch between what a newly-built spoke actually uses and what the
   hub expects from it, and that class of mismatch tends to fail *silently* (traffic just
   doesn't arrive, rather than an error telling you why) — worse than a hard failure, because
   nothing points you at the cause.

4. **Before touching anything already live, confirm there's a recovery path that doesn't
   depend on the thing you're changing.** If the only way to reach a box is through the exact
   mechanism you're about to change mid-flight, a mistake mid-migration can lock you out
   entirely. If there's an independent path (see the worked example below), a mistake is just
   something to fix on the next run, not an incident.

5. **Migrate already-live instances one at a time, verifying each before moving to the
   next.** Not a "re-run everything at once and see what happens" blast — confirm the first
   one actually came back up correctly before doing the second.

6. **Update every doc that states the old value as current, in the same pass** — not "later."
   A doc that's briefly wrong because you haven't gotten to it yet is exactly how these drift
   in the first place (see the repo-wide documentation audit this same guide's changelog
   references).

### Worked example: WireGuard spoke tunnel IP, `.2` → `.1` (2026-07-19)

**What changed:** every site firewall's own WireGuard tunnel address, within its own
`10.0.<site-octet>.0/24`, moves from `.2` to `.1` — matching the hub's (CLD's) own tunnel
address within *its* `/24` (`10.0.69.1`). This is a **readability convention, not a protocol
requirement** — confirmed safe before starting, not assumed: each site's `/24` is a private,
non-overlapping tunnel network (FAL's `10.0.76.0/24` and CLD's `10.0.69.0/24` never collide,
regardless of what last octet either uses), and the hub routes to each spoke via an explicit
`/32` host route (`add-wg-spoke.yml`), not subnet adjacency. The payoff is purely human: any
firewall's own wg0 address is now always `.1` in its own tunnel `/24`, full stop, instead of
"`.1` if it's the hub, `.2` if it's a spoke."

**Every place the old default lived (step 1 above, applied for real):**

| File | What it was |
|------|-------------|
| `ansible/playbooks/firewallme/roles/firewall/tasks/00_preflight_3_ask.yml` | The interactive prompt's default, for a spoke's own tunnel IP |
| `ansible/playbooks/firewallme/playbooks/add-wg-spoke.yml` | `spoke_tunnel_ip`'s default — what the **hub** registers as that peer's allowed source address |
| `bootstrap/web/provision/firewallme.sh` | `WG_SPOKE_DEFAULT_IP` — the break-glass script's own mirror of the same prompt |

**The trap step 2 warns about, hit for real while making this change:** `firewallme.sh` also
has a `SPOKE_TUNNEL_OCTET=2` variable, a few hundred lines away from `WG_SPOKE_DEFAULT_IP`,
that looks like the same thing on a bare grep for `.2`. It isn't. It's a sequential-slot
counter used only when interactively building a **hub** and adding multiple spoke *peers* to
it by hand — each new peer gets the next free octet **inside the hub's own `/24`**
(`10.0.69.2`, `10.0.69.3`, ...), a completely different, older addressing scheme from a time
before every site had its own `/24`. Changing it to match would have been wrong on two counts:
wrong scheme, and it would have collided with the hub's own `.1` inside that same `/24`. It
was read in full and left untouched.

**Why this is safe to roll out to live spokes one at a time (step 4 above):** Ansible reaches
every firewall over its VRK/WAN address, not over the WireGuard tunnel itself — nftables
always allows SSH from the VRK network regardless of the WireGuard tunnel's state (see
`group_vars/firewalls/main.yml`'s WAN-IP self-heal notes). A live spoke's WireGuard tunnel
being briefly down mid-migration does **not** lock Ansible out of managing that box. The
worst case is a temporary gap in that one site's cross-site traffic (AD replication, DFS, and
similar) — not an incident, and always recoverable by re-running the same two playbooks.

**Per-spoke migration procedure** (do this once per already-deployed spoke, one at a time):

1. Re-run the firewall role against the spoke. This is a full interactive run — every prompt
   in `00_preflight_3_ask.yml` fires again, not just the tunnel-IP one; accept the new `.1`
   default when it's asked. This rewrites the spoke's `wg0.conf` `Address =` line and
   restarts `wg-quick@wg0`.
2. Re-run `add-wg-spoke.yml` against the hub (`EXAFWLCLD001`) for that site. This updates the
   hub's `AllowedIPs` entry for that one spoke from `.2/32` to `.1/32` — the `blockinfile`
   marker is per-site, so this only touches that spoke's own `[Peer]` block, nothing else on
   the hub.
3. Verify on both ends: `wg show wg0` should show a recent handshake; `ping` the other side's
   tunnel IP.
4. If it doesn't come back: nothing is lost. SSH access is unaffected (see above) — check
   `journalctl -u wg-quick@wg0` on the spoke, then re-run both playbooks again. Neither is
   destructive or one-shot.

CLD's own hub tunnel IP is unaffected by any of this — it was already `.1`.

**Practical takeaway for a beginner:** a changed default is not the same thing as a completed
change. Everything built before the change still has the old value until someone deliberately
migrates it — and the migration deserves at least as much care as the original code change,
because it's the part that touches things already running.

---

## Understanding `ansible.cfg`

`ansible.cfg` is generated automatically by `ansibleme.sh` when the Ansible control node is
first set up, and is also committed to the repo (`ansible/ansible.cfg`) as the actual source
of truth — every setting and value below is taken directly from that committed file, with its
inline comments trimmed for readability (see `ansible/ansible.cfg` itself for the full comments,
including the 2026-07-09 ini-section-bug story referenced below):

```ini
[defaults]
interpreter_python = auto_silent
host_key_checking  = True

# firewallme's playbook uses a real Ansible role at a non-default location.
roles_path = playbooks/firewallme/roles

# Single, consolidated inventory location (see "Inventory and group_vars" above).
inventory = /home/ansible/ansible/configs/inventory

remote_user = ansible
private_key_file   = /home/ansible/ansible/configs/ansible-id_rsa

# Colourised output — see "Colourised Output" section below.
callback_plugins   = /home/ansible/ansible/callback_plugins
stdout_callback    = exa_pretty
callback_whitelist = exa_pretty
result_format      = yaml
bin_ansible_callbacks = True

forks = 50
timeout = 5
retry_files_enabled = True
retry_files_save_path = /tmp
display_skipped_hosts = False
display_failed_stderr = False

[callback_exa_pretty]
suppress_unreachable   = True
show_unreachable_hosts = False

[privilege_escalation]
become        = False
become_method = sudo
become_user   = root

[ssh_connection]
ssh_args = -o ControlMaster=auto -o ControlPersist=60s -o StrictHostKeyChecking=accept-new
pipelining = True
connect_timeout = 5

[persistent_connection]
command_timeout = 30
connect_retry_timeout = 15
```

Important settings and why they differ from a default Ansible installation:

| Setting | Value | Reason |
|---------|-------|--------|
| `host_key_checking` | `True` | `accept-new` (below) handles new hosts correctly, so `True` here only ever catches a *changed* fingerprint — a MITM safeguard, not a nuisance |
| `roles_path` | `playbooks/firewallme/roles` | The only role in this repo lives outside Ansible's playbook-relative default location |
| `inventory` | single path | See [Inventory and group_vars](#inventory-and-group_vars--the-part-that-isnt-optional) — this used to be two paths with incompatible group structures |
| `become` | **`False`** | Global privilege escalation is deliberately **off** — see [Understanding Sudo and Become](#understanding-sudo-and-become) below, this is not a mistake |
| `StrictHostKeyChecking` | `accept-new` | Trusts a host's key on first connect, but hard-fails on a *changed* key — unlike `no`, which silently accepts a changed key too |
| `forks` | `50` | Default is 5 — increased for an estate this size |
| `timeout` / `connect_timeout` | `5` | Short — hosts may be powered off and long waits aren't useful |
| `[persistent_connection]` | present | Required for network modules and larger parallel runs |

> **Note on `StrictHostKeyChecking=accept-new`:** this is a deliberate security improvement over `no`. With `no`, a changed host key (e.g. from a rebuilt node or a MITM attack) is silently accepted. With `accept-new`, new hosts are trusted on first connect, but a changed fingerprint for a known host causes a hard failure with a clear error message.

> **A real lesson in ini section semantics (2026-07-09):** an earlier version of this
> repo's committed `ansible.cfg` had `forks`, `timeout`, `retry_files_enabled`,
> `retry_files_save_path`, `display_skipped_hosts`, and `display_failed_stderr` sitting
> textually *after* a `[callback_exa_pretty]`/`[ssh_connection]` section header instead of
> under `[defaults]`. The file still parsed without error — ini section membership is purely
> positional (every `key = value` belongs to whichever `[section]` header appeared most
> recently above it), so there was no syntax error to catch, just six settings that were
> silently using Ansible's built-in defaults instead of the values written in the file
> (`forks=5` not `50`, `timeout=10s` not `5s`, etc.). Confirmed with Ansible's own
> `ansible.config.manager.ConfigManager` (`get_config_value_and_origin()` reports whether a
> setting came from the file or from Ansible's built-in default) — `ansible-config dump
> --only-changed -c ansible.cfg` is the quicker command-line equivalent for a spot check.
> **The takeaway: a config file that parses cleanly is not the same as a config file that
> does what it looks like it does** — worth an occasional `ansible-config dump --only-changed`
> against production to confirm the settings you expect are actually the ones in effect.

---

## Colourised Output — exa_pretty Callback

All Example Music Ansible playbooks use a custom callback plugin (`callback_plugins/exa_pretty.py`) that provides colourised terminal output following the same colour scheme as `firewallme.sh` and `ansibleme.sh`:

| Symbol | Colour | Meaning |
|--------|--------|---------|
| `[+]` | Green | Task ok / no change needed |
| `[→]` | Cyan | Task changed something |
| `[!]` | Yellow | Skipped / warning |
| `[✗]` | Red | Failed / unreachable |

This is enabled in `ansible.cfg` via:

```ini
stdout_callback   = exa_pretty
callback_whitelist = exa_pretty
```

### Verbose output and quiet ("demo") mode

Two independent knobs, added 2026-07-16 after repeatedly needing to fully swap to
`ANSIBLE_STDOUT_CALLBACK=default` just to see one task's real error detail:

**`-v` / `-vv` / `-vvv`** — works the same way it does for `ansible-core`'s own `default`
callback. No extra flags needed beyond the normal verbosity flags:

```bash
ansible-playbook -i configs/inventory playbooks/linux/tools.yml -v
```

At verbosity 1 and above, the full result dict is printed underneath every **ok/changed**
line — the same detail `-v` always gives you, just indented to stay readable under
`exa_pretty`'s formatting instead of replacing it. No change at all with no `-v` flags.

**Corrected, 2026-09-19** — this used to also gate **failed**/**unreachable** lines behind
`-v`, which meant a failure showed only its terse top-level `msg` (real example:
`non-zero return code`, with the actual `rc`/`stdout`/`stderr`/`cmd` that explain *why*
completely hidden) unless you already knew to re-run with `-v` first. That's backwards —
routine ok/changed output being terse by default is the right call, but the one case that
most needs full detail is exactly the one it was withheld from. **Failed and unreachable
results now always show the full result dict, with no `-v` needed** — verified live: the
same `command: /bin/false` failure that used to print only `non-zero return code` now shows
`cmd`, `rc`, `stdout`, and `stderr` immediately, no flags required. `-v`/`-vv`/`-vvv` still
control ok/changed detail exactly as before.

**`low_noise` mode** — for demos, or when you just want to see what actually changed without
pages of `no change` lines scrolling past. Skipped lines still show (useful to see which
conditional branches were skipped); only ok/no-change lines are suppressed. Two ways to turn it
on:

```bash
# per-run, no config file changes needed
ANSIBLE_EXA_LOW_NOISE=true ansible-playbook -i configs/inventory playbooks/linux/tools.yml
```

```ini
# or permanently, in ansible.cfg
[callback_exa_pretty]
low_noise = True
```

The two combine — `low_noise` still suppresses the no-change lines even with `-v` on, so you get
full detail on the changed/failed/skipped lines from a `low_noise` run without the no-change
noise burying them.

### Colour Constants — group_vars/all/colours.yml

The same ANSI colour codes used in the shell scripts are available as Ansible variables to all playbooks and roles. They are defined in `group_vars/all/colours.yml` and loaded automatically for every host in every play — no `vars_files` reference is needed.

```yaml
# group_vars/all/colours.yml
# Example Music Limited — ANSI colour constants
# Available in all playbooks, roles, and task files as {{ _c.G }}, {{ _c.R }} etc.
#
# Mapping mirrors firewallme.sh / ansibleme.sh line 128:
#   RED    \033[0;31m  → _c.R
#   GREEN  \033[0;32m  → _c.G
#   YELLOW \033[1;33m  → _c.Y
#   ORANGE \033[38;5;208m → _c.O
#   CYAN   \033[0;36m  → _c.C
#   WHITE  \033[1;37m  → _c.W
#   NC     \033[0m     → _c.NC (reset)

_c:
  R:  "\e[0;31m"
  G:  "\e[0;32m"
  Y:  "\e[1;33m"
  O:  "\e[38;5;208m"
  C:  "\e[0;36m"
  W:  "\e[1;37m"
  NC: "\e[0m"
```

Because it is in `group_vars/all/`, the `_c` dict is available everywhere without any import. Use it in `debug` task messages and `pause` prompt strings:

```yaml
- name: Show a colourised message
  ansible.builtin.debug:
    msg: "{{ _c.G }}[+]{{ _c.NC }} Task completed on {{ _c.W }}{{ inventory_hostname }}{{ _c.NC }}"

- name: Prompt operator with colour
  ansible.builtin.pause:
    prompt: |
      {{ _c.Y }}[!]{{ _c.NC }} Review the above carefully.
      Type {{ _c.G }}yes{{ _c.NC }} to proceed
```

> **Why `group_vars/all/` and not the role's `vars/` directory?** Placing it in `group_vars/all/` means the colour constants are available to every play — Windows playbooks, the bootstrap playbook, the firewall role, and any future playbooks — without needing a `vars_files:` reference in each one. A `vars/` file inside a role is only loaded when that role runs.

---

## Understanding Sudo and Become

**Privilege escalation is off by default in this repo** — `ansible.cfg`'s
`[privilege_escalation]` section sets `become = False` globally, not `True`. This is
deliberate, not an oversight: Windows hosts connect over SSH but have no `sudo` concept at
all, so a global `become = True` would break every Windows playbook the moment it tried to
escalate. Become is switched on only where it's actually needed — for the `linux` group —
via `group_vars/linux/main.yml`:

```yaml
# group_vars/linux/main.yml
# Privilege escalation for all Linux hosts.
ansible_become:        true
ansible_become_method: sudo
ansible_become_user:   root
```

`group_vars/all/main.yml` (loaded for every host, Linux and Windows alike) deliberately has
no `become` setting at all — only `group_vars/linux/main.yml` sets it, so only hosts in the
`linux` group ever escalate. This was "battle-tested" (`ansibleme.sh`'s own changelog wording)
after a global `become = True` genuinely broke Windows connectivity in an earlier version of
this repo — if you're tempted to move privilege escalation back to the global `[defaults]`/
`[privilege_escalation]` block for convenience, don't; it will break Windows again.

For a Linux host in the `linux` group, becoming root still requires the target host to
actually grant it — which is where passwordless sudo comes in:

```text
ansible@exadnsvrk001[~/ansible]$ sudo cat /etc/sudoers.d/ansible

# Ansible automation - full passwordless sudo
ansible ALL=(ALL) NOPASSWD: ALL
```

A common troubleshooting step is verifying whether passwordless sudo is functioning correctly on the target host itself, independent of what Ansible thinks it configured.

---

## Investigating Passwordless Sudo

The following commands were used during troubleshooting.

Verify group membership:

```text
ansible@exadnsvrk001[~/ansible]$ groups

ansible adm cdrom sudo dip users kvm
```

Verify effective permissions:

```text
ansible@exadnsvrk001[~/ansible]$ sudo -l

Matching Defaults entries for ansible on exadnsvrk001:
    env_reset, mail_badpass, secure_path=/usr/local/sbin\:/usr/local/bin\:/usr/sbin\:/usr/bin\:/sbin\:/bin, use_pty

User ansible may run the following commands on exadnsvrk001:
    (ALL : ALL) ALL
    (ALL) NOPASSWD: ALL
```

The important line is:

```text
(ALL) NOPASSWD: ALL
```

which confirms that passwordless sudo has been granted.

### When the ansible account is rejected entirely — not just for sudo

Real finding, live, 2026-07-16: a firewall node rejected *every* login as `ansible` — console and
SSH public-key auth both, not password auth specifically. `sudo -l`/groups checks above are moot if
you can't authenticate as the account at all in the first place.

Cause: `firewallme.sh` used to call `passwd -l ansible` right after creating the account, intending
"key/sudo only, no password auth." With `UsePAM yes` set (standard on every hardened SSH config in
this repo), `pam_unix`'s account phase rejects a *locked* account for every login method, not just
password — the lock and "no password set" are different things to PAM, and locking blocks
everything. Fixed at the source (the script now uses `usermod -p '*'` — sets a definite,
non-matching password hash instead of an administrative lock — never enables password auth, but
doesn't block key auth either), plus a healing task in `linux/tools.yml` for any node already
created under the old behaviour:

```bash
# what the healing task does, if you need to check or fix one by hand
sudo passwd -S ansible   # look for L (locked) in the second field
sudo usermod -U ansible  # clears the lock -- does NOT set or enable a real password
```

Don't reach for `passwd -u` here — on an account that never had a real password hash at all
(exactly what a bare `useradd` without `-p` leaves), `passwd -u` refuses outright ("would result in
a passwordless account") rather than clearing the lock. `usermod -U` doesn't have that guard.

---

## Verifying Sudoers Configuration

The configuration file permissions were checked:

```text
ansible@exadnsvrk001[~/ansible]$ ls -l /etc/sudoers.d/ansible

-r--r----- 1 root root 78 Jun 14 11:19 /etc/sudoers.d/ansible
```

The sudoers configuration was validated:

```text
ansible@exadnsvrk001[~/ansible]$ sudo visudo -c

/etc/sudoers: parsed OK
/etc/sudoers.d/README: parsed OK
/etc/sudoers.d/ansible: parsed OK
```

This confirms there are no syntax errors.

---

## Understanding Include Order

The following commands were executed:

```text
ansible@exadnsvrk001[~/ansible]$ sudo grep -n "sudo" /etc/sudoers
sudo grep -n "includedir" /etc/sudoers

49:# Allow members of group sudo to execute any command
50:%sudo        ALL=(ALL:ALL) ALL

54:@includedir /etc/sudoers.d
54:@includedir /etc/sudoers.d
```

This is important because `@includedir /etc/sudoers.d` appears after `%sudo ALL=(ALL:ALL) ALL`, which means the custom file `/etc/sudoers.d/ansible` is processed afterwards.

---

## Testing Passwordless Sudo Correctly

Many administrators use `sudo -v` when testing sudo. The following commands were used instead:

```text
ansible@exadnsvrk001[~/ansible]$ sudo -k
sudo id

uid=0(root) gid=0(root) groups=0(root)
```

and:

```text
ansible@exadnsvrk001[~/ansible]$ sudo -k
sudo whoami

root
```

These tests prove that sudo can execute privileged commands without prompting for a password.

---

## Reboot Verification

After troubleshooting, the server was rebooted:

```text
ansible@exadnsvrk001[~/ansible]$ sudo reboot
ansible@exadnsvrk001[~/ansible]$ Connection to 192.168.139.8 closed by remote host.
Connection to 192.168.139.8 closed.
```

The administrator then reconnected:

```text
knightmare@orangepipc:~$ ssh ansible@192.168.139.8
ansible@192.168.139.8's password:
```

The login banner confirmed successful startup:

```text
╔══════════════════════════════════════════════════════════════╗
║           EXAMPLE MUSIC LIMITED: exadnsvrk001            ║
╚══════════════════════════════════════════════════════════════╝

  Role     : DNS Server -- jukebox.internal
  Zone     : jukebox.internal  (708 A records, serial serial)

  ── Network ──────────────────────────────────────────────────
    DNS IP   : 192.168.139.8
    BIND9    : active

  ── System ───────────────────────────────────────────────────
    Uptime   : up 1 minute
    Load     : 0.27 0.15 0.06
    Memory   : 189MB used of 425MB
    Disk /   : 1.8G used of 3.7G (52%)
```

Passwordless sudo was tested again:

```text
ansible@exadnsvrk001[~]$ sudo -k
sudo whoami

root
```

System uptime immediately after reboot:

```text
ansible@exadnsvrk001[~]$ uptime
 18:39:12 up 1 min,  1 user,  load average: 0.25, 0.15, 0.06
```

This confirms that the sudo configuration remained functional after reboot.

---

## Verifying Collection Versions

Windows playbooks (`windows_bootstrap`, `windows_dc`, `windows_adschema`) depend on Ansible
**collections** — `ansible.windows`, `community.windows`, `microsoft.ad`, etc. — not just
`ansible-core` itself. Each playbook directory's own `requirements.yml` states the minimum
version needed and can be installed/upgraded with:

```bash
ansible-galaxy collection install -r playbooks/windows_bootstrap/requirements.yml --upgrade
```

**A version floor that's too loose doesn't fail until a specific module is actually used.**
Real incident, 2026-09-19: `tasks/locale_timezone.yml` calls `ansible.windows.win_timezone`.
`requirements.yml` required `ansible.windows >=2.0.0` — which a genuinely installed `2.5.0`
satisfied — but `win_timezone` wasn't promoted into `ansible.windows` from
`community.windows` until version **2.6.0** (confirmed against the collection's own real
changelog, not guessed). `2.5.0` predates the module existing under that name at all, so the
task failed with `couldn't resolve module/action 'ansible.windows.win_timezone'` — a
module-resolution error, not a connection or permissions problem, and easy to mistake for a
typo in the task itself when the task is actually just fine.

Check what's really installed, and where, before assuming a version constraint is doing its
job:

```bash
ansible-galaxy collection list ansible.windows community.windows
```

This lists every location Ansible searches, in priority order (`~/.ansible/collections`
before system-wide paths) — more than one copy of the same collection, at different
versions, is normal and not itself a problem; what matters is which one wins. Fixed here by
tightening `requirements.yml`'s floor to `>=2.6.0` and re-running the install command above
with `--upgrade` (a bare `install` without `--upgrade` does not touch an already-satisfying,
if outdated, existing install).

**Practical takeaway:** when a task fails with "couldn't resolve module/action" against a
module name that looks completely correctly spelled, suspect a collection version gap before
suspecting the task file — check the collection's own changelog for when that module was
added or moved, then check what's actually installed with `ansible-galaxy collection list`.

---

## Recommended Workflow for New Administrators

Before executing any unfamiliar playbook:

```bash
ansible-playbook -i configs/inventory --limit HOSTGROUP --check --diff --step playbook.yml
```

Review every task carefully. Once satisfied:

```bash
ansible-playbook -i configs/inventory --limit HOSTGROUP playbook.yml
```

Always verify inventory, target hosts, become configuration, and sudo permissions before running production changes. Specifically:

- **`-i` must point at `configs/inventory`** (or wherever `ansible.cfg`'s `inventory =`
  points) — a bare IP or a path that doesn't contain `group_vars`/`host_vars` will silently
  skip every group-specific variable. See [Inventory and group_vars](#inventory-and-group_vars--the-part-that-isnt-optional).
- **A brand-new host that isn't in the inventory yet** isn't necessarily a blocker — some
  chains (`windows_bootstrap`) register it dynamically for the run via `add_host`. Check
  whether the playbook you're running does this before hand-editing an `.ini` file.
- **Don't expect `become` to "just work"** on a host outside the `linux` group — it's off
  by default everywhere else, deliberately.
- **A second run reporting unexpected `changed` tasks is worth investigating**, not
  re-running until it goes green — see [Idempotency](#idempotency--why-re-running-a-playbook-is-safe).
- **On a multi-play chain (`site.yml`-style), watch which hosts actually scroll past on the
  first play or two before trusting the rest.** A `-e target_hosts=<ip>`/`-e target=<host>`
  flag being the officially documented way to scope a run does not guarantee every play in
  the chain actually reads that variable — see the real incident in
  [Idempotency](#idempotency--why-re-running-a-playbook-is-safe) above. More hosts in the
  output than you expect is worth stopping for immediately, even if every line says
  `no change`.
- **If a task fails with "couldn't resolve module/action" against a correctly-spelled
  module**, check installed collection versions before the task file — see
  [Verifying Collection Versions](#verifying-collection-versions) above.

---

## AD (`windows_adschema`) Troubleshooting One-Liners

These came out of one evening's live `populate_ad` debugging session against
`EXADCSFRD001` (2026-09-23). Every one below is a generalised, reusable
diagnostic *pattern* — not the literal commands from that session, which named
specific users/groups/computers that won't matter to a future problem. Swap in
whatever names are actually relevant. Each one answers a specific question you
can't always answer just by reading a playbook's recap line.

**Is this task genuinely hung, or just slow?**

A task that's been running a long time with no completion line yet is
ambiguous — Ansible gives you no "still working" signal. Check whether there's
real activity on the target:

```powershell
Get-WSManInstance -ResourceURI shell -Enumerate | Select-Object ShellId, Owner, State, @{N='RunningSeconds';E={((Get-Date) -[datetime]$_.ShellRunTime).TotalSeconds}}
Get-Process -Name wsmprovhost -ErrorAction SilentlyContinue | Select-Object Id, StartTime, CPU, @{N='RunningSeconds';E={((Get-Date) -$_.StartTime).TotalSeconds}}
```

Both empty means nothing is running remotely at all — a genuine hang, not just
a slow task. If either shows real, growing CPU time, it's working, just slow.

**Did a bug just disable (or enable) far more accounts than it should have?**

A single mis-scoped `enabled:` in a batched task can silently flip every
account's state on every run. This is the fastest way to catch it — compare
the split against a known-good baseline count:

```powershell
Get-ADUser -Filter * -SearchBase "OU=Sites,DC=jukebox,DC=internal" -Properties Enabled | Group-Object Enabled | Select-Object Name, Count
```

**Is an account stuck disabled with a genuinely valid password (not actually a password problem)?**

`New-ADUser`/`Set-ADUser` can fail with a password-complexity-flavoured error
even when the real problem is a separate enable-time validation race, not the
password itself. Checking `Enabled` and `PasswordLastSet` together tells you
which:

```powershell
$affected = 'user1','user2','user3'   # whatever's actually stuck
Get-ADUser -Filter * -Properties Enabled, PasswordLastSet |
  Where-Object { $_.SamAccountName -in $affected } |
  Select-Object SamAccountName, Enabled, PasswordLastSet
```

A real, recent `PasswordLastSet` with `Enabled: False` means the password
write succeeded and something else is blocking the enable — not a bad
password.

**Does a group actually have the members it's supposed to (not just exist)?**

A group can exist correctly, with the right name and attributes, and still be
completely empty if the membership-add step never ran or targeted the wrong
object:

```powershell
Get-ADGroup -Filter "SamAccountName -eq 'SomeGroup'" -Properties Members |
  Select-Object Name, SamAccountName, @{N='MemberCount';E={$_.Members.Count}}
```

**A specific `Get-ADUser`/`Get-ADComputer -Filter "Name -eq '...'"` came back empty — did the object land somewhere else entirely?**

Before concluding an object was never created, widen the search across *any*
object class and *both* Name and SamAccountName — a naming/identity mismatch
between what you expect and what actually exists is common enough to check
first:

```powershell
Get-ADObject -Filter "Name -like '*PARTOFNAME*' -or SamAccountName -like '*PARTOFNAME*'" -Properties SamAccountName, ObjectClass |
  Select-Object Name, ObjectClass, SamAccountName, DistinguishedName |
  Format-Table -AutoSize -Wrap
```

**Is there a duplicate device/user hiding under a given OU subtree?**

This is the live-AD complement to `at_have_ryggen_fri/check_ad_data_integrity.py`
(harness section 43) — that check only catches a duplicate SamAccountName in
the *source JSON* before it's ever pushed; this one catches it directly in
live AD, useful when checking a subtree you suspect has drifted from the data
for some other reason:

```powershell
Get-ADObject -Filter * -SearchBase "OU=SomeOU,OU=Users,...,DC=jukebox,DC=internal" -Properties ObjectClass |
  Group-Object Name | Where-Object { $_.Count -gt 1 } | Select-Object Name, Count
```

**Did a manager/reference attribute actually resolve to the right object?**

A DN-valued reference (manager, in this example) can silently point at the
wrong object, or fail to resolve at all, without necessarily throwing an
error every time:

```powershell
Get-ADUser -Identity someuser -Properties Manager |
  Select-Object Name, @{N='Manager';E={ if ($_.Manager) { (Get-ADUser -Identity $_.Manager).Name } else { '(none)' } }}
```

**A general caution that produced most of the above**: a clean recap line
(`failed=0`, "All items completed") is proof nothing *crashed* — it is not
proof the change actually landed the way you intended. Every fix above got a
real `Get-AD*` check against live AD before being trusted, not just a clean
re-run. One of these checks was itself initially wrong because a multi-line
paste broke a PowerShell command mid-flight without erroring loudly (a
`-ErrorAction`/value pair got split across lines) — if a count looks
suspicious (e.g. `0` where you expected a real number), re-run the exact
command on one line before trusting it.

---

## Changelog

| Date | Change |
|------|--------|
| 2026-06-14 | Initial document |
| 2026-06-20 | Updated `ansible.cfg` to reflect current `ansibleme.sh`-generated config (`ansible.builtin.default` callback, `result_format`, `StrictHostKeyChecking=accept-new`, `forks`, `[persistent_connection]`) |
| 2026-06-20 | Added colourised output section — `exa_pretty` callback and `group_vars/all/colours.yml` |
| 2026-07-09 | Major expansion: added "How This Repository Is Organised" (`benarbejde/` single source of truth), "Inventory and group_vars" (the `host_group_vars` plugin mechanism, why it only auto-loads from inside the loaded inventory path, and the symlink-rejected/real-move fix), "Dynamic Inventory Registration" (`add_host` in `windows_bootstrap`'s preflight), and "Idempotency" (the `target`/`target_hosts` `hosts:` pattern bug found in the 2026-07-09 chain audit). Rewrote "Understanding ansible.cfg" against the actual committed `ansible/ansible.cfg` (previous version was stale and internally inconsistent with the Colourised Output section below it — it showed `ansible.builtin.default` as the callback when `exa_pretty` had already been rolled out). Corrected "Understanding Sudo and Become": the previous version stated `become = True` as the current global setting — it is, and must stay, `False`; Linux-only escalation lives in `group_vars/linux/main.yml`, and a global `become = True` previously broke Windows connectivity in production. |
| 2026-07-09 | While writing the `ansible.cfg` section against the real file, found `forks`/`timeout`/`retry_files_enabled`/`retry_files_save_path`/`display_skipped_hosts`/`display_failed_stderr` were textually inside the wrong `[section]` and silently inert — confirmed with `ansible.config.manager.ConfigManager`, not just by reading the file. Fixed the real `ansible/ansible.cfg` (all 6 now verified reading from the file), and added the "real lesson in ini section semantics" callout in "Understanding ansible.cfg" above. |
| 2026-07-18 | Added "Bootstrapping the Base Nodes" — a worked, address-accurate walkthrough building `EXAANSCLD001`, `EXAPVECLD001`, `EXAFWLCLD001`, and `EXADCSCLD001` from a bare Proxmox hypervisor, plus `EXAFWLFAL001` as the WireGuard end-to-end proof. Every address traced against `sites.csv`/`devices.csv`/`address_policy.csv` (caught and corrected one real discrepancy along the way: CLD's PVE1 slot is `192.168.69.5`, on CLD's own LAN, not `192.168.139.x`) and against `docs/proxmox/Procedure-PVE-Node-Onboarding.md`'s own worked example. Also found `docs/buildsheets/buildsheet-firewall.md`'s `wget` for `firewallme.sh` omits the real `/provision/` path segment — flagged, not fixed (out of scope for this section). |
| 2026-07-19 | Added "Renumbering / Reworking Live Conventions" — a general checklist for any future change to a default/convention that already has live instances built against the old value (find every hardcoded copy including break-glass script mirrors, don't trust a grep match without reading the surrounding code, change every default together, confirm a recovery path independent of what's changing, migrate live instances one at a time, update docs in the same pass), with the 2026-07-19 WireGuard spoke tunnel IP change (`.2` → `.1`) as the first worked example — including a real trap hit while making it (`firewallme.sh`'s unrelated `SPOKE_TUNNEL_OCTET` legacy hub-building counter, which looked like the same convention on a bare grep and wasn't). |
| 2026-07-24 | Reviewed "5. Proving WireGuard end-to-end" against a real live WireGuard debug session (`EXAFWLCLD001`/`EXAFWLBRT001`) — the core walkthrough was already accurate, but the verification step only checked tunnel-level health (`wg show`, ping the hub's own tunnel address), which is exactly what looked perfect for hours while a real bug (CLD's `nftables` black-site exclusion dropping all `wg0 → LAN` forward traffic, `19dd5da`) silently blocked every spoke from reaching anything behind the hub's LAN. Added a callout with the real LAN-client test that actually catches this class of bug, plus a short note on the tunnel-IP input validation added the same session (`6c3527b`). |
| 2026-08-03 | Added "Real-World Invocations — Day 2: Already-Onboarded Hosts", three worked examples of the same playbooks used above but invoked against hosts that already exist, per Robert's request: a routine firewall re-run (`90-firewall.yml`, plus why `serial: 1` — added 2026-07-31 — matters the moment more than one host is targeted at once, not for a single `-e target=`); a domain controller re-run confirming the `windows_bootstrap` `[B0]` DefaultShell failsafe actually holds after its own `ansible_shell_type` bug was fixed (`00-preflight.yml`'s `bootstrap` tag has to run, so this is the full form, not `windows_dc/README.md`'s narrower "DC stages only"); and a full, untagged `bind9-dns.yml` rebuild of `EXADNSVRK001`, including the real `--tags zones,reload` trap hit this session (the old, superseded Play 1 — never reads `devices.csv`, so two freshly-added devices sat correctly generated but never made it into the live zone until the full run actually ran `zones-full`), with the real captured completion banner and `host` lookup proving it worked. |
| 2026-09-17 | Corrected a stale claim in §4: Windows hosts become reachable over SSH after OOBE, not WinRM — this estate's real connection method since `Install-OpenSSH.ps1`/`connection.yml`, WinRM was never actually current. Added a new callout after §4, "A gotcha: manually preparing a Windows box for Ansible" — live, 2026-09-17, a manually-built ARM64 Windows Server 2025 test box (EXAANSFRD001's network) had OpenSSH installed and running by hand but no Windows Firewall rule for TCP/22, which presented as Ansible's own SSH connection worker crashing ("A worker was found in a dead state") rather than a clean connection-refused — misleading enough that it looked like an `ansible-core`/`sshpass` bug at first. The real automated path (`SetupComplete.cmd` → `Install-OpenSSH.ps1`) already creates this firewall rule; the gotcha only bites when someone runs the OpenSSH setup commands by hand instead. |
| 2026-09-19 | **Corrected a stale, actively misleading claim** in "Idempotency": the previous account of a 2026-07-09 `target`/`target_hosts` fix did not match the real files as of this date (the actual state was the reverse of what was described, and it had never been fixed). Replaced with the real 2026-09-19 incident: every play in `windows_bootstrap/site.yml`'s chain except `00-preflight.yml` only checked `{{ target | default('all') }}`, a variable never set anywhere — a run invoked exactly as `site.yml`'s own header documents (`-e target_hosts=<ip>`) silently ran every play past preflight against `hosts: all`, the entire estate. Caught only because an unrelated bug (`ansible.windows.win_timezone`, next entry) happened to abort the run first. Fixed all 19 affected playbooks and pushed. Added "When `-i configs/inventory` fails to parse at all" under Inventory and group_vars — root-caused the same day via delta-debugging: this `ansible-core`'s default `INVENTORY_IGNORE_EXTS` includes `.ini`/`.cfg`, so a directory of nothing-but-`.ini` files silently parsed as empty; fixed by pinning the list explicitly in `ansible.cfg`. Added "A second, live example of the bare-IP inventory_hostname trap" — `main.ini`'s `[ansiblehosts]` group had the same bare-IP-plus-comment bug as the `rudder.ini` example already in this guide; fixed by sourcing from `devices.csv`'s `ANS` role row (already the real source of truth for this data) instead of hand-deriving it a second time. Added "Verifying Collection Versions" — `ansible.windows.win_timezone` failed to resolve because the installed collection (2.5.0) predated the version (2.6.0) that module was promoted into `ansible.windows` from `community.windows`; `requirements.yml`'s floor was too loose to catch it. |
| 2026-09-19 | **Fixed a real gap in `exa_pretty` itself**, found live chasing a Chocolatey install failure that printed only `non-zero return code` with no further detail: "Verbose output and quiet mode" previously said the full result dict (stdout/stderr/rc/cmd) was shown at `-v` and above for ok/changed/failed/unreachable alike — true for ok/changed, but that meant a **failure** withheld the exact detail needed to diagnose it unless you already knew to re-run with `-v`. Fixed `callback_plugins/exa_pretty.py` so failed/unreachable results always show full detail with no `-v` needed; ok/changed are unaffected. Verified end-to-end with a real failing task before and after the fix. |
| 2026-09-19 | **Corrected a second, more serious stale claim**, in "Dynamic Inventory Registration — `add_host`": it previously showed `add_host: name: "{{ target_hostname \| upper }}"` and claimed (as "confirmed empirically") that this let a *later, separately-imported* play's `hosts:` pattern see the new registration. A real `site.yml` run against `EXADCSFRD001`, immediately after the `target_hosts` fix above, proved this false: `import_playbook` resolves every play's `hosts:` line at parse time, before any play — including the one doing the `add_host` — has run a single task, so no later chained play could ever see it; `15-locale-timezone.yml` kept targeting the original raw connection IP with none of `windows_nodes`' `group_vars` attached and died `UNREACHABLE`. Verified the actual fix (`add_host: name: "{{ inventory_hostname }}"` — the identity *that play itself* already resolved, which every later play's identical `hosts:` expression also resolves to) with an isolated two-play test harness before touching the real file, matching this guide's own "build the smallest possible reproduction" principle from the Inventory and group_vars section above. Rewrote the section's explanation and added a general takeaway about `import_playbook`'s parse-time host resolution applying beyond this one bug. |
| 2026-09-21 | Full read-through review ahead of the PFY building PHI and DET, per Robert's request. **Corrected two related, critical inaccuracies**, both stemming from the same wrong assumption that `windows_dc/site.yml` chains or includes `windows_bootstrap` stages — it never has, at any point in its git history; it is five `import_playbook`s of its own DC-specific plays only, full stop. (1) §4 (`EXADCSCLD001`) showed a single `windows_dc/site.yml` invocation as if it handled rename/static-IP/DNS *and* DC promotion together, describing `00-preflight.yml`'s `add_host` as running "in the flesh" as part of that command. Rewritten to show the real two-step sequence (`windows_bootstrap/site.yml` then `windows_dc/site.yml`, separate invocations), grounded in the `EXADCSFRD001` build completed live this same day (`failed=0`), plus a callout on not trusting a pre-flight summary's *decision* as proof of *application* (see the DNS-application-gap incident, same day — [[feedback_decision_correct_is_not_applied_confirmed]]). (2) The "Domain controller — re-running to confirm a fix actually held" example (added 2026-08-03) showed `windows_dc/site.yml --skip-tags bootstrap`/without it as exercising the `[B0]` DefaultShell failsafe — `windows_dc/site.yml` has no `bootstrap` tag and never did, so this was a silent no-op that happened to still complete successfully, masking the error. The `[B0]` failsafe actually lives in `windows_bootstrap/00-preflight.yml`'s own `bootstrap` tag; corrected the example to re-run `windows_bootstrap/site.yml` instead, retitled the section to match. Also found and fixed the same stale claim, independently, in `ansible/playbooks/windows_dc/README.md`'s "Playbook order" and "Usage" sections (its "Full run"/"DC stages only" examples referenced the same non-existent `bootstrap` tag) — confirmed via full git history back to the module's first commit that `site.yml` there never had one. Read the remainder of the document (Sudo/Become, Collection Versions, Recommended Workflow, Changelog) against current repo state — no further inaccuracies found. |
| 2026-09-23 | Added the correct `linux/tools.yml` invocation for redeploying a single fixed `benarbejde/` file to the control node itself, under "A worked example: `jukebox.example.tdf`" — found live fixing a bad `ad_users.json` record during the `EXADCSFRD001` `windows_adschema` population: the deploy task copies from the *local git checkout*, not GitHub, so running `tools.yml` without a preceding `git pull` silently redeploys the stale file and reports `no change` on the exact task you were relying on, indistinguishable at a glance from the fix having genuinely landed. |
| 2026-09-24 | Added "AD (`windows_adschema`) Troubleshooting One-Liners" — 7 generalised `Get-AD*` diagnostic patterns (hung-vs-slow task check, domain-wide Enabled sanity check, stuck-disabled-with-valid-password check, real group membership count, broad any-class/any-name search, duplicate-object-under-a-subtree check, manager/reference resolution spot-check) distilled from one evening's live `populate_ad` debugging session that found and fixed 8 real bugs across `ad_users.json`/`ad_groups.json`/`ad_computers.json`/the playbooks themselves. Written as reusable templates, not the session's literal (incident-specific) commands. |
| 2026-10-04 | Added two new "Real-World Invocations — Day 2" subsections. "WireGuard duplicate peer cleanup — preview, then apply" — `dedupe-wg-peers.yml`'s real preview/apply/`CONFIRM` sequence against `EXAFWLCLD001`, with real captured output (3 unmanaged duplicate peer blocks — `FAL`/`ODE`/`LIV` — found and removed, `ok=14 changed=2 skipped=6 failed=0`). "Picking up just the PS7 profile fix — `--tags ps7_setup`" — the narrower, tag-scoped `windows_bootstrap` re-run for an already-built box that only needs `ps7_setup.yml`'s own content reapplied (e.g. the 2026-10-03 Solarized colour fix); explicitly notes the live confirmation that day actually came from a full, untagged run against `EXADCSGOT001`, not this tag-scoped form in isolation. |
| 2026-10-04 | **Corrected the previous entry's own "not yet independently live-tested" caveat** on the `--tags ps7_setup` form — it since was, confirming `last_ansible_run`/the new `last_ansible_play` field both moved correctly while `bootstrapped_at`/`bootstrapped_by` stayed frozen, against `EXADCSGOT001`. Added a new top-level section, "Targeted Runs — Reapplying One Specific Fix Without a Full Rebuild", at Robert's request ("that is exactly the kind of thing someone can break, then we need a 'targeted' ansible run") — the general `--list-tasks`-first discipline, a cross-reference to the PS7 example above, and a full worked example for the PuTTY Default Settings fix (`--tags choco_packages --skip-tags choco_upgrade`), including the real gotcha found live: `--tags choco_packages` alone also matches "Upgrade all Chocolatey packages", since Ansible's `never` tag only blocks an *untagged* run, not an explicitly-tagged one — confirmed via `--list-tasks` before ever advising the command, then live-confirmed via `reg query ... /s` against `EXADCSGOT001` showing all 4 registry values correctly set. |
| 2026-10-04 | Added `--limit <host>` explicitly throughout this document (both Targeted Runs examples and the day-0/day-2 bootstrapping walkthrough) — Robert's ask, preferring `--limit`'s explicit "this host only" statement. Added a bold/italic/underlined NB on both genuine bare-IP first-run examples (`EXADCSCLD001`'s forest-root build, and the general first-ever-run form) explaining why `--limit` cannot substitute for `-e target_hosts=` there specifically. See `docs/ExampleMusic_Beginners_Guide.md`'s corrected `--limit` table for the full, repo-wide picture. |
| 2026-10-04 | Added a third "Targeted Runs" worked example: refreshing `/etc/example-music`'s CSVs/JSONs on `EXAANSCLD001` (`--tags example_music --limit EXAANSCLD001`) -- Robert's follow-up ask, recognising this as "our old friend" the control-node freshness drift he'd already hit before. None of `linux/tools.yml`'s 11 benarbejde-file deploy tasks carried any tag at all until now; tagged them all `example_music`, matching the existing convention in `proxmox/playbooks/30-example-music.yml`. Confirmed via `--list-tasks` that only the real deploy tasks (plus the always-tagged nodeinfo refresh) are in scope -- deliberately excludes the one-time freshness-reminder MOTD/systemd-timer deployment, which only detects staleness, never fixes it. |
| 2026-10-04 | **Corrected the PuTTY Default Settings "Targeted Runs" example's own "Live-confirmed" claim** -- it was real but incomplete: the 4-value registry read-back it cited genuinely matched, but Robert actually opening a fresh PuTTY window afterward found the font still hadn't taken. Root cause: PuTTY's Default Settings is a complete session record (PuTTY's own GUI only ever writes complete ones, ~200 values), not a sparse overlay merged with PuTTY's own defaults for anything missing -- the 4-value key left Font genuinely installed and even selectable by hand in PuTTY's own Font dialog, but silently unapplied to a brand-new session, since real companion values (FontCharSet, FontIsBold, FontQuality, FontVTMode) were entirely absent. Fixed by reproducing a genuinely working key by hand and exporting it, now committed as `ansible/playbooks/windows_bootstrap/playbooks/files/putty_default_settings.reg` -- the task does a full `reg import` of it instead of a 4-value reconstruction. |
| 2026-10-10 | Added a fourth "Targeted Runs" worked example: "Proxmox theme/sensor refresh only -- `--tags proxmorph`" -- Robert's ask, re-running `proxmox/site.yml` against `EXAPVEVRK001` (now explicitly a production hypervisor with live VMs) to pick up ProxMorph theme updates without touching anything else. Read all 10 `proxmox/playbooks/*.yml` stage files in full before answering, plus fetched and read the real, current upstream `install.sh` (unpinned, fetched fresh from `main` every run by this repo's own design) to confirm it only ever restarts `pveproxy` (backgrounded, web-UI/API only -- never qemu/pve-cluster/corosync) and takes its own backup before patching `Nodes.pm`. Also confirmed `00-preflight.yml`'s already-onboarded detection gates off the two genuinely live-state-touching stages (`20-ansible-access.yml`, `50-systemd-units.yml`) by default. Live-confirmed clean afterward: ran fine, refreshed only the proxmorph stage. |
| 2026-10-10 | Added a new top-level section, "Adding Additional Domain Controllers" -- Robert's ask, building `EXADCSCLD001` as a second DC onto the already-running `jukebox.internal` forest (`EXADCSGOT001` holds it), distinct from Section 4's forest-root walkthrough. Covers the manual OpenSSH bootstrap step needed for a plain GUI install (skips the autounattend chain entirely), the real meaning of `windows_bootstrap`'s per-*site* "first DC for this site" prompt versus `windows_dc`'s separate per-*forest* one, how `dc_source_resolution.yml`'s dual-source (`devices.csv` + `ad_computers.json`) candidate lookup resolves the existing forest's DC automatically over TCP/389, and verification commands (`netdom query fsmo`, `repadmin /showrepl`) rather than trusting a clean recap. Explicitly scopes out FSMO transfer (separate, manual, change-controlled, never automated here) and flags the `exclude_dc_computer_accounts` safeguard for any later `populate_ad` run, referencing the real `INC-2026-09-26-GOT-DC-DISABLE` incident that guard exists because of. Verified every claim against the real current `00-dc-preflight.yml`/`dc_source_resolution.yml`/`sites.csv` before writing, not from memory. |
| 2026-10-10 | **Fixed a real command gap, hit live building `EXADCSCLD001` the same day**: both Section 4's Step 1 and this same day's new "Adding Additional Domain Controllers" Step 1 showed `ansible-playbook -i configs/inventory playbooks/windows_bootstrap/site.yml -e target_hosts=<ip>` with no comma-form `-i "<ip>,"` -- `windows_bootstrap/site.yml` chains every play via `import_playbook`, which resolves `hosts:` once at parse time for the whole chain, so a raw IP not already a real inventory host never matches anything; the real run printed `[WARNING]: Could not match supplied host pattern, ignoring: <ip>` once and silently ran all 19 plays against zero hosts -- every play header printed, every `vars_prompt` question got asked, `PLAY RECAP` came back blank, nothing on the box changed at all. The command's own existing 2026-10-04 correction note ("`--limit <dhcp-ip>`, the same value already in `-i`") was itself a tell this was missing -- that phrase only makes sense if an earlier version of the command actually had the IP in `-i`. Fixed both commands to the two-`-i` form `windows_bootstrap/site.yml`'s own header usage comment has documented the whole time (`-i <ip>, -e target_hosts=<ip>`), and added an explicit callout at each site explaining why the comma is load-bearing, not cosmetic. |
| 2026-10-10 | Added "Filing a generated or typed DSRM password into KeePass" under "Adding Additional Domain Controllers" -- Robert's ask, filing `EXADCSCLD001`'s own real DSRM password for the first time. Verified the exact `kpcli_wrapper.py` invocation and prompt order against the real script before writing it (interactive-only by design, never accepts either password as a CLI argument), and flagged a real asymmetry worth knowing: `add_entry` overwrites an existing entry at the same path on a second run (`show` then `edit`-if-found), unlike `00-dc-preflight.yml`'s own Phase F KeePass-sync mechanism, which always adds a new, separately-marked entry instead. |
| 2026-10-11 | Added "Recognizing this when it bites you mid-run" under "Refreshing `/etc/example-music`'s CSVs/JSONs" -- Robert's ask ("this has caught me before"), after hitting the real `[example-music-gate] FAIL` error live running `bind9-dns.yml` against `EXADNSFRD001` from `EXAANSFRD001`. The gate fires on the *control node*'s own `/etc/example-music/` copy (via `delegate_to: localhost`), not the target host -- confirmed from the real pasted output, which showed `EXADNSFRD001` as perfectly reachable while the failure was entirely about `EXAANSFRD001`'s stale served files. `git pull` alone never refreshes those; added the real error text verbatim (so it's recognisable/searchable next time) plus the fix command and a "form the habit" callout to run the `example_music` refresh after any pull that touches `benarbejde/`. |
| 2026-10-12 | **Updated "Filing a generated or typed DSRM password into KeePass"**: Robert's explicit reversal of Phase F's own 2026-10-01 "Ansible never writes DSRM to KeePass" decision -- now files the finalised value automatically via `keepass_credential_sync.yml`, same add-not-overwrite mechanism, driven by Robert's own stated worry about never risking an overwritten/lost DSRM credential ("better to have two records than none"). The three-source check-then-refuse-to-generate decision logic itself is unchanged. Kept the manual `kpcli_wrapper.py` path documented below as a still-valid fallback for older runs, rather than deleting it. Same change upgraded `keepass_credential_sync.yml`'s conflict-suffix from date-only to date+time, to avoid a same-day collision if a credential conflicts twice in one day -- benefits every existing caller of that shared task, not DSRM-specific. |
| 2026-10-12 | Added "Setting up KeePass automation on an additional control node" -- found live rebuilding `EXADCSFRD001` from `EXAANSFRD001`: the KeePass sync automation needs a local master-password copy and the vault itself, neither ever set up on a control node other than the main one, surfacing as a `no_log`-censored "unknown error". Documents `ansibleme.sh`'s new Section 6c (same day) and gives the equivalent manual commands for a fresh, standalone vault, verified end-to-end against real throwaway paths before writing them up. Explicitly flagged this is never a way to rotate an existing shared vault's password. Also corrects a real mistake made live the same session: `~/benarbejde/...` was checked first and wrongly assumed to be the right path -- `~/ansible` is a symlink into `~/example_music_infra/ansible`, but there is no equivalent symlink for `benarbejde/`, which only exists at the real repo root (`~/example_music_infra/benarbejde/`). |
| 2026-10-12 | Replaced "What's deliberately not covered here" (FSMO transfer) with a real worked example -- all 5 roles moved `EXADCSGOT001` → `EXADCSCLD001` live, confirmed via `netdom query fsmo` on both DCs. Documents: verifying health/replication first; a real post-reboot clock-skew incident on CLD (`KRB_AP_ERR_TKT_NYV`, self-corrected by Windows Time once network access to the PDC was restored) and a `DFSR` found `Stopped`; a known-benign `dcdiag` `KnowsOfRoleHolders`/`DsBindWithSpnEx` "Access is denied" anomaly confirmed bidirectional between these two DCs with SPNs/services all otherwise healthy, root cause still genuinely unconfirmed; and the probe-one-role-first approach that confirmed `Move-ADDirectoryServerOperationMasterRole` (ADWS-based) isn't affected by that legacy RPC quirk before transferring the remaining 4 roles. |
| 2026-10-24 | Added "Onboarding a TrueNAS NAS/SAN -- Worked Example (`EXANASFAL001`)", a new top-level section before "Real-World Invocations -- Day 2" -- the real `playbooks/truenas/site.yml --user=truenas_admin -k` command used to build `EXANASFAL001` for real, across many live-debugged re-runs. Highlights the single most generally-useful lesson from the whole exercise: `--user`/`-u` on the command line is Ansible's *lowest*-precedence source of all, genuinely beaten by any inventory `group_vars`/`host_vars` setting `ansible_user` (as `group_vars/all/main.yml` does, estate-wide) -- worth knowing any time a CLI user override seems to be silently ignored. The rest of that chain's real history (a genuine third-party collection bug, automated ZFS pool creation, a VM-disk-serial quirk) is deliberately left as a pointer to `git log`/commit history rather than catalogued here -- out of scope for a beginner's walkthrough. |
| 2026-11-05 | Added "Quick reference -- the same four commands the control node's own MOTD shows", right after "Order of operations for a firewall that needs Zabbix fixed or added" -- Robert's ask, keeping the MOTD (`ansibleme.sh` v1.43.0, new `linux/tools.yml`/`zabbix_agent.yml`/`windows_bootstrap/site.yml`/`90-firewall.yml` entries in its own "Quick reference" banner) and this guide showing the same four commands rather than drifting apart. Three were already documented almost verbatim in the section just above; the new one, `windows_bootstrap/site.yml -e target=<hostname> --limit <hostname>`, is explicitly the Day-2 already-onboarded form, with a pointer back to the two-`-i` comma form for a genuinely new box and a note on why `-e target=` and `--limit` both carry the hostname (the real 2026-09-19 `hosts: all` incident, not redundancy). |
| 2026-11-05 | Updated the "Quick reference" block above to match `ansibleme.sh` v1.43.1 -- Robert pasted the exact banner he wanted (reordered, wider 16-char label column, "Onboard Win" spelled out as "Onboard Windows"). Three paths in his paste didn't match the real repo (`proxmox/pve_onboard.yml` doesn't exist -- real file is `proxmox/site.yml`; `playbooks/90-firewall.yml` and `playbooks/zabbix_agent.yml` were both missing their own subdirectory) -- confirmed via `find` against the real checkout before applying, not copied blind; see `ansibleme.sh`'s own v1.43.1 changelog entry for the full detail. |
| 2026-11-05 | Added "Hub AllowedIPs self-heal -- preview, then apply", right after "WireGuard duplicate peer cleanup" -- `heal-hub-allowedips.yml`'s real preview/apply/`CONFIRM` sequence against `EXAFWLCLD001`, with real captured output. First live run found the gap was estate-wide (8 spokes still missing their own WAN address, not just the one that surfaced it), confirming `INC-2026-10-30-WG-ALLOWEDIPS` was never fully rolled out past the two spokes originally tested. Also documents a real bug that first run hit (`'sites_csv_path' is undefined` -- a role-only default this standalone play didn't inherit, same issue `add-wg-spoke.yml` already solved back on 2026-07-16, missed the first time round). Robert's explicit call: keep this as its own standalone playbook rather than folding it into an existing one for now, but make sure it's documented here. |
| 2026-11-05 | Added "Spoke unreachable, AllowedIPs already correct -- check for the missing CLD-LAN route", right after the AllowedIPs self-heal section -- a second, distinct cause of the same "unreachable from `EXAANSCLD001`" symptom, hit live on FAL/MCR/LND after AllowedIPs and the PresharedKey were both already confirmed correct. Root cause is asymmetric routing (the shared VRK gateway, `192.168.139.254`, has no route back to CLD's own LAN, `192.168.69.0/24`), already fixed in `wan.nmconnection.j2` on 2026-10-30 via `fw_cld_vrk_ip` but, same bug class as the AllowedIPs gap, never rolled out to every already-built spoke. Documents the manual `nmcli` hotfix (the same "path of last resort" pattern as `INC-2026-10-30-WG-ALLOWEDIPS`'s own hotfix commands) plus a `qm guest exec` form for reaching a box via its own Proxmox host's QEMU guest agent when no other out-of-band path is convenient -- including the two real gotchas (`qm guest exec` is async and needs a follow-up `exec-status` call; it runs as root by default, so `sudo` is dropped). |
| 2026-11-05 | Added "PVE scripts + systemd units only, no access/network/cluster changes -- `--tags scripts,systemd_units`", right after "Full BIND9 rebuild" -- Robert's ask, a scoped `proxmox/site.yml` run touching only `40-scripts.yml`/`50-systemd-units.yml`. Documents why `-e pve_force_full_onboard=true` is passed explicitly even though an undefined-variable `default(true)` fallback would quietly do the same thing once `--tags` skips `00-preflight.yml`'s onboarded-check task -- an implicit side-effect isn't the same as a deliberate, auditable flag, matching this repo's existing `pve_force_full_onboard`/`bootstrap_force` convention. Also flags the one real live effect (`zabbix-agent` restart via the NIC-guard drop-in's handler) and the presumption that the target is already a real `pvenodes` inventory member. |
| 2026-11-20 | Added a "Minimal install, no NetworkManager at all" note under "Spoke unreachable, AllowedIPs already correct -- check for the missing CLD-LAN route" -- same asymmetric-routing root cause, hit live rebuilding `EXAFWLLIV001` from scratch as a bare Debian Trixie install with nothing on it yet (no `nmcli`, no nftables, no WireGuard peer -- all genuinely ruled out in turn before landing on this, not assumed). Fix is the same static route via `ip route add` directly instead of `nmcli connection modify`, since there's no NetworkManager to ask. Also added as its own Step 8 in `docs/wireguard/Troubleshooting-fwl-post-v2v.md`. |
| 2026-12-09 | **Removed `-e ansible_host=<ip>` from Steps 3 and 5's documented firewall-build commands and added a `[!CAUTION]` banner to both.** Found live rebuilding `EXAFWLABD001` the night of 2026-12-08/09: that override is the single highest-precedence variable source in Ansible, so it doesn't just set the primary target's address -- it also silently hijacks `10_register_spoke_on_hub.yml`'s delegate_to (a bare IP with no inventory entry of its own), making the hub-registration task run against the spoke itself instead of the real hub. No error, no failed task -- just a nonsensical self-referential peer block on the spoke's own `wg0.conf` and a hub that never gets the spoke's real key, invisible without a `-vvv` trace. Both steps' commands now rely on `ssh_preflight_with_fallback.yml`'s existing, safe WAN-IP fallback (added 2026-10-23, host-scoped `set_fact`, not a global extra-var) instead, with the override kept as a documented last resort only. |
| 2026-12-09 | Added a `[!IMPORTANT]` banner to Step 3 (cross-referenced from Step 5) covering the two end-of-run prompts on a fresh firewall build -- "Activate WAN interface now?" and "Reboot at the end of this run?" -- both need **N**, confirmed live re-running `90-firewall.yml` fully untagged against `EXAFWLABD001` the same night: a single run already does everything in one pass (`ok=213 changed=29 failed=0`, nftables/WireGuard/hub registration/SSH hardening+MOTD/Cockpit/finish all applied), it's only WAN activation/`dnsmasq`/`wg-quick@wg0` that defer to protect the live session from being dropped mid-run. One plain manual `reboot` afterward is what actually brings those up -- not a second `ansible-playbook` invocation, which would just confirm "no change" everywhere. |

---

*Example Music Limited — Internal Infrastructure Documentation*
*Do not distribute outside the organisation*
*Credentials: See password manager — never store passwords in this document*
