#!/usr/bin/env python3

"""
Proxmox Environment Audit Tool

This script audits a Proxmox cluster against infrastructure conventions used
in the EXA lab environment.

It validates:

- Hostname structure (EXA + ROLE + SITE + ###)
- VLAN tagging vs site subnet conventions
- Role-based NIC policy
- Proxmox pool placement
- Backup configuration presence
- devices.csv VM-capable rows vs real Proxmox VMs -- built/missing/planned/
  unexpected (--check-vms, see VM_CAPABLE_ROLES)

The environment uses deterministic naming and networking rules where:

SITE → subnet third octet → VLAN ID → pool name

Example:
GLA → 192.168.141.0/24 → VLAN 141 → pool "GLA"

======================================================================
Proxmox Inventory Auditor
======================================================================

Full Version History:

v1.0   - Initial release
        • Basic inventory vs Proxmox VM comparison
        • Simple IP matching
        • Output [FOUND]/[FAILURE] flags
        • Hard-coded single IP per VM
        • 4-space indentation

v1.1   - Minor fixes
        • Fixed IP parsing for inventory
        • Added basic getent fallback for hostname resolution
        • Corrected minor output alignment

v1.2   - Multiple IPs handling
        • VMs can now have multiple IP addresses
        • Loopback and link-local IPs ignored
        • Updated output formatting for multiple IPs

v1.3   - Color coding introduced
        • [CONNECTED], [RUNNING], [WARNING], [FAILURE]
        • ANSI colors for better readability
        • Added info(), ok(), warn(), err() functions

v1.4   - DNS + getent hostname resolution
        • resolve_dns_or_getent() returns both IP and hostname
        • Fallback if DNS fails
        • Multiple attempts for matching inventory hosts

v1.5   - Confidence scoring
        • HIGH: hostname match
        • MEDIUM: IP match
        • LOW: unresolved
        • Flags list introduced for NO_IP, NO_BACKUP, SUBNET_MISMATCH

v1.6   - Subnet support
        • --subnet argument added
        • Checks if VM IPs fall within subnet
        • Marks SUBNET_MISMATCH in flags

v1.7   - Backup detection
        • detect_backups() queries cluster backup jobs
        • Flags NO_BACKUP if VM not in any backup job
        • Supports all-inclusive backup jobs (all=1)

v1.8   - [MISMATCH] status
        • VM name always wins
        • IPs are helpful, mismatch between inventory IP and VM IP flagged
        • Replaces older [FOUND]/[FAILURE] logic for running VMs

v1.9   - Audit improvements
        • Properly detects VMs not in inventory
        • Handles VMs with no IP addresses
        • Duplicate IP detection added

v2.0   - Clean-up & stability
        • 2-space indentation
        • Fixed inventory ↔ VM ↔ hostname matching
        • Proper getent parsing: returns IP and hostname
        • Status flags updated: [CONNECTED], [RUNNING], [WARNING], [FAILURE], [MISMATCH]
        • Colour coding preserved
        • History header updated to track all prior versions

v2.1   -  Enumerate mismatches
        • Added [MISMATCH] flag when inventory IP differs from VM IP
        • Preserved full history, multi-IP handling, subnet, and backup checks

v2.2   - Clean handling
        • Improved Proxmox authentication error handling
        • Script now exits cleanly on connection or credential failure
        • Prevents Python traceback crashes when API login fails

v2.3   - Pool verification
        • Added Proxmox pool validation
        • VM pool now checked against site code derived from hostname
        • Flags [Failure] when VM pool does not match expected site

v3.0   - NIC Parsing
        • Added role-aware multi-NIC parsing and validation
        • Script now inspects all NICs (net0..netN) in VM configuration
        • Implemented firewall NIC policy (≥1 untagged WAN + ≥1 tagged LAN)
        • Added infrastructure role enforcement (single NIC expected)

v3.1   - VLAN Tagging checks
        • Added multi-NIC role support for automation and monitoring systems
        • Roles such as ANS, MON, LAB may have multiple NICs
        • Validates VLAN tags against known site VLAN list

v4.0   - Hosts and Ansible inventory generation
        • --generate-hosts   generates /etc/hosts from sites.csv
        • --generate-inventory  generates Ansible inventory from sites.csv
        • Both can be used standalone (no Proxmox connection needed)
        • Hosts file: all known static IPs per site, grouped by role,
          sorted by subnet octet descending within each role group
        • Ansible inventory: INI format, grouped by role and by
          ansible_region, plus [all:vars] with common vars
        • BRD (legacy alias for BER) skipped -- BER entries cover it
        • EXARTR (.1) included in both -- unmanaged hardware, useful reference
        • Cross-check mode: --audit + --generate-hosts flags together
          flag discrepancies between live Proxmox state and expected hosts

v3.2   - Refactoring for maintenence 
        • Refactored code formatting to consistent two-space indentation
        • Normalised whitespace and removed excessive blank lines
        • Added function documentation and inline comments
        • Removed unused imports for improved maintainability

v5.0   - devices.csv integration
        • --devices-csv flag to specify devices.csv path (single source of
          truth for all devices across all sites)
        • devices.csv loaded alongside sites.csv when present, used by
          --validate-devices (generate_hosts/generate_inventory derive
          purely from sites.csv via _site_hosts() and never actually
          consumed the loaded devices list, despite what this entry used
          to claim -- corrected in v5.1 below)
        • --validate-devices  validates devices.csv structure and cross-checks
          site codes against sites.csv, flags unknown sites, duplicate IPs,
          HostOctet conflicts against SUFFIX_MAP convention
        • CLD/FRD black swan handling: rows for these cloud_site-family hub
          sites bypass convention checks -- both deliberately reuse empty
          standard slots (e.g. PBX on the SBC octet) rather than following
          the standard site SUFFIX_MAP
        • BRD site preserved as legacy code pending BER rename on reunification
        • Non-networked assets (blank HostOctet) included as comments in
          generated hosts file and skipped from Ansible inventory

v5.1   - 2026-07-07: schema update for exceptions-only devices.csv
        • devices.csv is now exceptions-only (see benarbejde/generate_inventory.py);
          its columns changed from Site,Hostname,HostOctet,Role,OS,Notes to
          Site,Type,Number,HostOctet,OS,ConnectionType,Managed,Notes. Updated
          _load_devices() to derive hostname/role from Type+Number instead of
          reading now-nonexistent Hostname/Role columns (was silently
          producing blank hostname/role for every row -- .get() with a
          default doesn't raise on a missing column)
        • validate_devices()'s hardcoded SUFFIX_MAP replaced with
          _load_address_policy(), reading benarbejde/address_policy.json --
          the same source generate_inventory.py and bind9-dns.yml use. This
          also fixes a real inaccuracy in the old hardcoded copy: it had .1
          as EXAFWL (RTR only as an alt) and .254 as EXARTR, backwards from
          the corrected convention (RTR is .1; FWL is .253 AND .254)

v5.2   - 2026-07-17: domain hardcoded as "jukebox.internal" in every generated
          FQDN (--generate-hosts/--generate-inventory) despite
          benarbejde/ad_forest.json existing as the single source of truth for
          this since 2026-07-09 (a mirrored copy already ships alongside this
          script at bootstrap/web/proxmox/ad_forest.json via the pre-commit
          sync hook, same as sites.csv/devices.csv). Added _load_domain(),
          mirroring _load_sites()'s own 3-tier lookup, and replaced every
          functional "jukebox.internal" with EXA_DOMAIN. Verified live, not
          just syntax-checked: --generate-hosts produced 789 correct host
          entries with the real domain substituted.

v5.3   - 2026-12-03: --check-vms + Solarized colours
        • Added check_missing_vms() / --check-vms: compares devices.csv's
          VM-capable rows (VM_CAPABLE_ROLES, a documented presumption -- no
          devices.csv/role_codes.csv column marks "runs as a Proxmox guest")
          against real Proxmox VM names from get_vms(), reports Built/
          Missing/Planned/Extra. Genuinely new -- despite v1.9's "Properly
          detects VMs not in inventory" claim, no function anywhere in this
          file actually cross-checked devices.csv/inventory against vms;
          validate_hostname() only checked each inventory line's own format.
        • --site CODE[,CODE...] scopes the comparison -- devices.csv covers
          every site in the estate but get_vms() only sees the one cluster
          --host points at; without a site filter every other site's rows
          read as false "missing" findings.
        • --include-role TYPE (repeatable) adds a Type to the VM-capable set
          for a single run -- e.g. RTR for ABD/FAL, where the router really
          is a Debian VM (2026-10-23/2026-09-26), unlike most other sites'
          genuinely physical RTR hardware.
        • _load_devices() now also reads the Planned column (a real
          devices.csv column this loader silently never read before) so
          new-site boilerplate not yet built reports as Planned, not Missing.
        • Replaced the old bright-ANSI 16-colour palette (class C, codes
          91-96) with the standard Solarized -> xterm-256 approximation
          across the whole script, not just the new check (Robert, 2026-12-03:
          "colour code it ... using solarised colour schemes so it doesn't
          look horrid").

v5.4   - 2026-12-03: --inventory made optional for audit mode
        • Real live failure: a plain `--host ... --user ... --check-vms
          --site ABD` run hard-errored with FileNotFoundError on a
          nonexistent hosts.txt before reaching any check at all --
          --inventory was unconditionally required for ALL of audit mode
          despite only validate_hostname() ever consuming it; --check-vms/
          check_nic_policy/check_pool/check_backup all read live Proxmox
          state directly and never needed a file. --inventory is now
          optional; validate_hostname() is skipped (with a one-line notice)
          when it isn't given, instead of being demanded for runs that
          never wanted it.

======================================================================
"""

import argparse
import getpass
import sys
import re

from proxmoxer import ProxmoxAPI
from proxmoxer.backends.https import AuthenticationError

class C:
  """
  Solarized-palette ANSI 256-colour constants for terminal output.

  Replaces the old bright-ANSI 16-colour set (\\033[91m..\\033[96m) -- legible,
  but clashes badly against a real Solarized terminal theme (Robert, 2026-12-03:
  "colour code it ... so it doesn't look horrid"). Codes below are the
  widely-used Solarized -> xterm-256 approximation (the same mapping
  solarized.vim/tmux-colors-solarized ship), not a from-scratch guess.
  """
  GREEN  = "\033[38;5;64m"   # solarized green
  RED    = "\033[38;5;160m"  # solarized red
  YELLOW = "\033[38;5;136m"  # solarized yellow
  ORANGE = "\033[38;5;166m"  # solarized orange -- "expected but not built"
  VIOLET = "\033[38;5;61m"   # solarized violet -- "built but not expected"
  CYAN   = "\033[38;5;37m"   # solarized cyan -- section headers
  BLUE   = "\033[38;5;33m"   # solarized blue
  RESET  = "\033[0m"


# Site data loaded from sites.csv (single source of truth)

import csv as _csv_mod
import os as _os
import json as _json_mod

def _load_sites(csv_path=None):
    """
    Load site data from sites.csv.
    Searches: same directory as this script, then current working directory,
    then /etc/example-music/sites.csv.
    Override with SITES_CSV environment variable or csv_path argument.
    """
    if csv_path is None:
        csv_path = _os.environ.get("SITES_CSV")
    if csv_path is None:
        script_dir = _os.path.dirname(_os.path.abspath(__file__))
        candidates = [
            _os.path.join(script_dir, "sites.csv"),
            _os.path.join(_os.getcwd(), "sites.csv"),
            "/etc/example-music/sites.csv",
        ]
        for p in candidates:
            if _os.path.isfile(p):
                csv_path = p
                break

    if not csv_path or not _os.path.isfile(csv_path):
        print("ERROR: sites.csv not found.")
        print("  Looked in: script directory, cwd, /etc/example-music/sites.csv")
        print("  Set SITES_CSV=/path/to/sites.csv to override.")
        import sys; sys.exit(1)

    sites = {}
    with open(csv_path, newline="", encoding="utf-8") as f:
        for row in _csv_mod.DictReader(f):
            code   = row["Site"].strip().upper()
            subnet = row["Subnet"].strip()
            octet  = int(subnet.split(".")[2]) if subnet and subnet != "N/A" else None
            sites[code] = {
                "city":           row["City"].strip(),
                "country":        row["Country"].strip(),
                "country_code":   row["CountryCode"].strip(),
                "subnet":         subnet,
                "octet":          octet,
                "gateway":        row["Gateway"].strip(),
                "dc":             row["DC"].strip(),
                "fw":             row["FW"].strip(),
                "timezone":       row["Timezone"].strip(),
                "ansible_region": row["AnsibleRegion"].strip(),
                "entity":         row.get("Entity", "Example Music Limited").strip(),
            }
    return sites

SITES        = _load_sites()
SITE_OCTET   = {code: s["octet"]   for code, s in SITES.items() if s["octet"] is not None}
SITE_CITY    = {code: s["city"]    for code, s in SITES.items()}
SITE_COUNTRY = {code: s["country"] for code, s in SITES.items()}
SITE_SUBNETS = {code: s["subnet"]  for code, s in SITES.items() if s["subnet"] != "N/A"}
SITE_CODES   = set(SITES.keys())

""" SITE_SUBNETS derived from CSV above -- used by audit checks below. """


def _load_domain(json_path=None):
    """
    Load the AD forest domain (domain_fqdn) from ad_forest.json -- single
    source of truth since 2026-07-09, same file used across windows_dc/
    windows_bootstrap/windows_adschema/rudder_servers/bindme.sh/rudderme.sh.
    Searches: same directory as this script, then current working directory,
    then /etc/example-music/ad_forest.json. Override with AD_FOREST_JSON
    environment variable or json_path argument. Mirrors _load_sites()'s own
    3-tier lookup above.
    """
    if json_path is None:
        json_path = _os.environ.get("AD_FOREST_JSON")
    if json_path is None:
        script_dir = _os.path.dirname(_os.path.abspath(__file__))
        candidates = [
            _os.path.join(script_dir, "ad_forest.json"),
            _os.path.join(_os.getcwd(), "ad_forest.json"),
            "/etc/example-music/ad_forest.json",
        ]
        for p in candidates:
            if _os.path.isfile(p):
                json_path = p
                break

    if not json_path or not _os.path.isfile(json_path):
        print("WARNING: ad_forest.json not found -- falling back to jukebox.internal.")
        print("  Looked in: script directory, cwd, /etc/example-music/ad_forest.json")
        print("  Set AD_FOREST_JSON=/path/to/ad_forest.json to override.")
        return "jukebox.internal"

    with open(json_path, encoding="utf-8") as f:
        return _json_mod.load(f)["domain_fqdn"]


EXA_DOMAIN = _load_domain()


# =============================================================================
# DEVICES.CSV -- exceptions only as of 2026-07-07 (see benarbejde/generate_inventory.py
# and benarbejde/address_policy.csv) -- it does NOT contain a row for every
# standard-slot device (router, BMC, PVE node, DC, provisioning server, SBC,
# firewall) any more, only devices that don't fit that pattern.
# =============================================================================
# CLD BLACK SWAN:
#   CLD (192.168.139.0/24) is the provisioning network. Its devices have
#   manually assigned IPs that do not follow the standard addressing convention.
#   Convention checks are bypassed for all rows where Site == "CLD".
#
# Schema: Site,Type,Number,HostOctet,OS,ConnectionType,Managed,Notes
#   Type+Number -- role code + instance number; hostname is derived as
#                  EXA<Type><Site><Number, zero-padded to 3>, same convention
#                  generate_inventory.py uses (build_hostname()).
#   HostOctet   -- host portion of IP only. Blank = non-networked asset.
#   Full IP     -- derived as sites.csv subnet base + HostOctet, straight from
#                  SITES (which already has the real per-site subnet, CLD and
#                  VRK included -- no special-casing needed here; a hardcoded
#                  CLD_SUBNET_BASE override used to force every CLD row onto
#                  192.168.139.x, which was wrong for CLD's own LAN devices
#                  (ANS/RDR/SVR/PBX/UFC, correctly 192.168.69.x) and only
#                  happened to look right for the vRACK-resident ones
#                  (DNS/PRV/FWL-WAN, which are Site=VRK in devices.csv, not
#                  CLD, and so were never affected by the override anyway).
# =============================================================================

def _load_address_policy(policy_path=None):
  """
  Load the standard addressing convention from address_policy.csv (JSON until 2026-07-30 --
  same on-disk format change as devices.csv/sites.csv/role_codes.csv already went through
  earlier; this was the last one still JSON). One row per octet: Type,Octet,Multi,Notes.
  Searches: same directory as this script, then cwd, then
  /etc/example-music/address_policy.csv. Override with ADDRESS_POLICY_CSV
  environment variable or policy_path argument.

  Returns a flat {octet_str: TYPE} dict (e.g. {"1": "RTR", "10": "DCS", ...}) --
  this is the single source of truth also used by generate_inventory.py and
  bind9-dns.yml; do not hardcode a second copy of these offsets here.
  """
  if policy_path is None:
    policy_path = _os.environ.get("ADDRESS_POLICY_CSV")
  if policy_path is None:
    script_dir = _os.path.dirname(_os.path.abspath(__file__))
    candidates = [
      _os.path.join(script_dir, "address_policy.csv"),
      _os.path.join(_os.getcwd(), "address_policy.csv"),
      "/etc/example-music/address_policy.csv",
    ]
    for p in candidates:
      if _os.path.isfile(p):
        policy_path = p
        break

  if not policy_path or not _os.path.isfile(policy_path):
    print("WARNING: address_policy.csv not found -- convention-conflict checks "
          "in --validate-devices will be skipped.")
    print("  Looked in: script directory, cwd, /etc/example-music/address_policy.csv")
    print("  Set ADDRESS_POLICY_CSV=/path/to/address_policy.csv to override.")
    return {}

  suffix_role = {}
  with open(policy_path, newline="", encoding="utf-8") as f:
    for row in _csv_mod.DictReader(f):
      suffix_role[row["Octet"].strip()] = row["Type"].strip()
  return suffix_role

def _load_devices(csv_path=None):
  """
  Load device data from devices.csv.

  Searches: same directory as this script, then cwd,
  then /etc/example-music/devices.csv.
  Override with DEVICES_CSV environment variable or csv_path argument.

  Returns a list of dicts: site, hostname (derived from Type+Site+Number,
  same convention as generate_inventory.py's build_hostname()), host_octet,
  role (= Type), os, connection_type (ssh/winrm/telnet/snmp/http/none, see
  benarbejde/role_codes.csv's Code/ConnectionMethod columns -- moved out of
  address_policy.json 2026-07-20), notes, subnet_base, full_ip
  (resolved from sites.csv; empty string if HostOctet is blank).

  Non-networked assets (blank HostOctet) are included with empty full_ip.
  Returns empty list (not an error) if devices.csv is not found.
  """
  if csv_path is None:
    csv_path = _os.environ.get("DEVICES_CSV")
  if csv_path is None:
    script_dir = _os.path.dirname(_os.path.abspath(__file__))
    candidates = [
      _os.path.join(script_dir, "devices.csv"),
      _os.path.join(_os.getcwd(), "devices.csv"),
      "/etc/example-music/devices.csv",
    ]
    for p in candidates:
      if _os.path.isfile(p):
        csv_path = p
        break

  if not csv_path or not _os.path.isfile(csv_path):
    return []

  devices = []
  with open(csv_path, newline="", encoding="utf-8") as f:
    for row in _csv_mod.DictReader(
      (line for line in f if not line.startswith("#")),
    ):
      site = row.get("Site", "").strip().upper()
      if not site or site == "SITE":
        continue

      host_octet = row.get("HostOctet", "").strip()
      role = row.get("Type", "").strip().upper()
      number = row.get("Number", "").strip()
      hostname = f"EXA{role}{site}{int(number):03d}" if role and number.isdigit() else ""

      # Resolve subnet base -- straight from SITES, correct for every site including CLD/VRK
      if site in SITES and SITES[site].get("subnet") not in (None, "N/A"):
        parts = SITES[site]["subnet"].split(".")
        subnet_base = f"{parts[0]}.{parts[1]}.{parts[2]}"
      else:
        subnet_base = ""

      full_ip = f"{subnet_base}.{host_octet}" if subnet_base and host_octet else ""

      devices.append({
        "site":        site,
        "hostname":    hostname,
        "host_octet":  host_octet,
        "role":        role,
        "os":          row.get("OS", "").strip(),
        "connection_type": row.get("ConnectionType", "").strip().lower(),
        "notes":       row.get("Notes", "").strip(),
        "subnet_base": subnet_base,
        "full_ip":     full_ip,
        # Planned column was a real devices.csv column this loader never read --
        # added for check_missing_vms() below, which needs to tell "not built
        # yet, by design" (Planned=yes new-site boilerplate) apart from
        # "expected live, but actually missing" (the real gap it reports).
        "planned":     row.get("Planned", "").strip().lower(),
      })

  return devices


def validate_devices(devices, sites=None):
  """
  Validate devices.csv content.

  Checks:
    - Site code exists in sites.csv (CLD is a special case, always valid)
    - Hostname follows EXA+ROLE+SITE+NNN pattern
    - HostOctet is numeric (when present)
    - No duplicate full IPs within a site (excluding blank octets)
    - Warns if HostOctet falls inside DHCP pool (.100-.249) for non-CLD/FRD sites
    - Warns if HostOctet conflicts with address_policy.csv's standard
      assignment for a different role

  CLD/FRD rows bypass convention checks -- see CLD BLACK SWAN note.
  """
  if sites is None:
    sites = SITES

  hostname_re = re.compile(r"^EXA[A-Z]{3}[A-Z]{3}[0-9]{3}$")

  # octet -> expected Type, loaded from address_policy.csv (the same source
  # generate_inventory.py and bind9-dns.yml use) -- not a separately
  # maintained copy that can drift, and not the old .1/.254 assignment this
  # dict used to hardcode (RTR is .1, FWL is .253/.254 -- see
  # benarbejde/generate_inventory.py's ALLOWED_SITE_OVERLAP comment history).
  suffix_role = _load_address_policy()

  errors = []
  warnings = []
  seen_ips = {}  # site -> set of full_ips

  for dev in devices:
    site = dev["site"]
    hostname = dev["hostname"]
    octet = dev["host_octet"]
    role = dev["role"]
    full_ip = dev["full_ip"]

    # Unknown site
    if site not in sites and site != "CLD":
      errors.append(f"{hostname}: unknown site code '{site}'")
      continue

    # Hostname pattern
    if hostname and not hostname_re.match(hostname):
      warnings.append(f"{hostname}: does not match EXA+ROLE+SITE+NNN pattern")

    # Non-numeric octet
    if octet and not octet.isdigit():
      errors.append(f"{hostname}: HostOctet '{octet}' is not numeric")
      continue

    # CLD/FRD black swan -- skip convention checks. Both are cloud_site-family
    # hub sites that deliberately reuse empty standard slots (e.g. PBX sitting
    # on the SBC octet, since neither has a real SBC of its own) rather than
    # following the normal per-site convention.
    if site in ("CLD", "FRD"):
      continue

    # Duplicate IP within site
    if full_ip:
      seen_ips.setdefault(site, set())
      if full_ip in seen_ips[site]:
        errors.append(f"{hostname}: duplicate IP {full_ip} in site {site}")
      else:
        seen_ips[site].add(full_ip)

    # DHCP pool warning
    if octet and octet.isdigit():
      oct_int = int(octet)
      if 100 <= oct_int <= 249:
        warnings.append(
          f"{hostname}: HostOctet {octet} is inside DHCP pool (.100-.249) -- "
          "may be a DHCP client or wrong IP"
        )

    # Convention conflict
    if octet and octet in suffix_role:
      expected = suffix_role[octet]
      if role != expected:
        warnings.append(
          f"{hostname}: HostOctet {octet} conventionally assigned to {expected} "
          f"but role is {role}"
        )

  return errors, warnings


def print_device_validation(devices):
  """Run and print device validation results."""
  header("devices.csv Validation")
  errors, warnings = validate_devices(devices)

  if not errors and not warnings:
    status("Running", f"devices.csv: {len(devices)} rows -- no issues found")
    return

  for e in errors:
    status("Failure", e)
  for w in warnings:
    status("Warning", w)

  if errors:
    print(f"\n{C.RED}[!] {len(errors)} error(s) found in devices.csv{C.RESET}")
  if warnings:
    print(f"\n{C.YELLOW}[!] {len(warnings)} warning(s) found in devices.csv{C.RESET}")


""" Roles expected to have exactly one NIC """
INFRA_ROLES = {"DCS","SQL","APP","FSR"}

""" Roles allowed to have many NICs """
MULTI_ROLES = {"ANS","MON","LAB"}


def header(title):
  """Print a coloured section header."""
  print(f"{C.CYAN}==== {title} ===={C.RESET}")


def status(state, message):
  """Print a coloured status line."""
  colours = {
    "Running": C.GREEN,
    "Failure": C.RED,
    "Warning": C.YELLOW,
    "Built":   C.GREEN,
    "Missing": C.ORANGE,
    "Planned": C.YELLOW,
    "Extra":   C.VIOLET,
  }
  print(f"{colours.get(state, C.RESET)}[{state}] {message}{C.RESET}")


def connect(args):
  """
  Connect to the Proxmox API.

  Handles authentication and connection failures cleanly so the script
  does not crash with a Python traceback.
  """
  try:
    return ProxmoxAPI(
      args.host,
      user=args.user,
      password=args.password,
      verify_ssl=False
    )
  except AuthenticationError:
    status("Failure", "Authentication to Proxmox failed")
    sys.exit(2)
  except Exception as e:
    status("Failure", f"Unable to connect: {e}")
    sys.exit(2)


def get_pools(proxmox):
  """
  Build a dictionary mapping VMID → pool name.

  Pools correspond to site codes (GLA, EDI, etc).
  """
  pools = {}

  for pool in proxmox.pools.get():
    name = pool["poolid"]
    members = proxmox.pools(name).get()["members"]

    for member in members:
      if member["type"] == "qemu":
        pools[member["vmid"]] = name

  return pools


def parse_nics(config):
  """
  Extract NIC definitions from a VM config.

  Returns a list of dictionaries describing each NIC.
  """
  nics = []

  for key, val in config.items():
    if not key.startswith("net"):
      continue

    vlan = None
    bridge = None

    if "bridge=" in val:
      bridge = val.split("bridge=")[1].split(",")[0]

    if "tag=" in val:
      vlan = int(val.split("tag=")[1].split(",")[0])

    nics.append({
      "nic": key,
      "bridge": bridge,
      "vlan": vlan
    })

  return nics


def get_vms(proxmox):
  """
  Retrieve VM information from all nodes in the cluster.

  Collects:
  - VM name
  - NIC configuration
  - IP configuration
  - pool membership
  - backup flag
  """
  vms = {}
  pools = get_pools(proxmox)

  for node in proxmox.nodes.get():
    node_name = node["node"]

    for vm in proxmox.nodes(node_name).qemu.get():
      vmid = vm["vmid"]
      config = proxmox.nodes(node_name).qemu(vmid).config.get()

      name = vm["name"]
      ips = []

      # Extract IP if cloud-init IP config exists
      if "ipconfig0" in config:
        try:
          ip = config["ipconfig0"].split(",")[0].split("=")[1]
          ips.append(ip.split("/")[0])
        except Exception:
          pass

      nics = parse_nics(config)
      backup = config.get("backup", "0") == "1"

      vms[name] = {
        "vmid": vmid,
        "node": node_name,
        "ips": ips,
        "nics": nics,
        "pool": pools.get(vmid),
        "backup": backup
      }

  return vms


def validate_hostname(inventory):
  """
  Validate hostname structure from inventory.

  Expected format:
  EXA + ROLE + SITE + ###
  """
  header("Inventory Hostname Structure")

  pattern = re.compile(r"^EXA[A-Z]{3}[A-Z]{3}[0-9]{3}$")

  for host in inventory:
    if not pattern.match(host):
      status("Failure", f"{host} invalid hostname format")
      continue

    site = host[6:9]

    if site not in SITE_SUBNETS:
      status("Failure", f"{host} unknown site {site}")
    else:
      status("Running", f"{host} hostname valid")


def check_nic_policy(vms):
  """
  Validate NIC configuration according to VM role.
  """
  header("VM NIC Policy Validation")

  for name, data in vms.items():
    if len(name) < 9:
      continue

    role = name[3:6]
    site = name[6:9]
    nics = data["nics"]

    tagged = [n for n in nics if n["vlan"]]
    untagged = [n for n in nics if not n["vlan"]]

    if role == "FWL":

      if not untagged:
        status("Failure", f"{name} firewall missing untagged WAN NIC")
        continue

      if not tagged:
        status("Failure", f"{name} firewall missing tagged LAN NIC")
        continue

      status("Running", f"{name} firewall NIC policy valid")

    elif role in INFRA_ROLES:

      if len(nics) != 1:
        status("Failure", f"{name} has {len(nics)} NICs but role expects one")
        continue

      expected_vlan = int(SITE_SUBNETS[site].split(".")[2])
      vlan = nics[0]["vlan"]

      if vlan != expected_vlan:
        status("Failure", f"{name} VLAN {vlan} expected {expected_vlan}")
      else:
        status("Running", f"{name} NIC policy valid")

    elif role in MULTI_ROLES:

      valid_vlans = [int(s.split(".")[2]) for s in SITE_SUBNETS.values()]

      for nic in tagged:
        if nic["vlan"] not in valid_vlans:
          status("Failure", f"{name} NIC {nic['nic']} invalid VLAN {nic['vlan']}")
          break
      else:
        status("Running", f"{name} {len(nics)} NICs valid")

    else:
      status("Running", f"{name} NICs unchecked role {role}")


def check_pool(vms):
  """
  Validate that each VM is placed in the correct Proxmox pool.
  """
  header("Proxmox Pool Placement")

  for name, data in vms.items():
    site = name[6:9]

    if data["pool"] != site:
      status("Failure", f"{name} pool {data['pool']} expected {site}")
    else:
      status("Running", f"{name} pool correct")


def check_backup(vms):
  """
  Check whether each VM has Proxmox backup enabled.
  """
  header("Proxmox Backup Coverage")

  for name, data in vms.items():
    if data["backup"]:
      status("Running", f"{name} backup configured")
    else:
      status("Warning", f"{name} has no backup job")


# devices.csv Types presumed to run as a Proxmox guest VM. No devices.csv/
# role_codes.csv column actually marks this (confirmed -- role_codes.csv
# documents Category/ConnectionMethod per Type, nothing like "is_vm"); this
# set is built from role_codes.csv's own prose notes (RUD: "Proxmox VM", RDR:
# "not a Proxmox VM", PVE/ILO/RAC/BMC/ESX/VCT are hypervisor/BMC/other-
# hypervisor layers, not guests) plus this estate's confirmed-live builds
# (FRD/VRK's DCS rows, CLD/FAL/ABD/BRT's FWL rows). RTR is deliberately left
# OUT by default -- most sites' RTR rows are genuine physical hardware, even
# though ABD and FAL are real, confirmed exceptions (Debian-VM routers,
# 2026-10-23/2026-09-26) -- pass --include-role RTR for a site where it's
# known to be a VM rather than silently assuming it everywhere.
VM_CAPABLE_ROLES = {
  "DCS", "SVR", "SRV", "ANS", "DNS", "RUD", "ZAB", "RMM", "SLT", "CLP",
  "SBC", "PBX", "NAS", "PBS", "FWL", "UFC",
}


def check_missing_vms(devices, vms, site_filter=None, roles=None):
  """
  Compare devices.csv's VM-capable rows against real Proxmox VM names
  (from get_vms()) and report what's built, what's expected but missing,
  what's planned-but-not-built-yet (not an alarm), and (informationally)
  what Proxmox has that devices.csv doesn't expect at all.

  site_filter: comma-separated site code(s) to scope the comparison to.
  Strongly recommended -- devices.csv covers every site in the estate, but
  get_vms() only ever sees the one Proxmox cluster --host points at. Without
  a site filter, every OTHER site's VM-capable rows get reported as
  "missing" too, which is noise, not a finding.
  """
  header("Proxmox VM Coverage vs devices.csv")

  roles = roles or VM_CAPABLE_ROLES
  site_filter_set = (
    {s.strip().upper() for s in site_filter.split(",")} if site_filter else None
  )
  if site_filter_set is None:
    print(f"{C.YELLOW}[Warning] no --site given -- comparing against every "
          f"site in devices.csv; expect noise unless --host is a whole-"
          f"estate cluster{C.RESET}")

  expected, planned = {}, {}
  for dev in devices:
    if not dev["hostname"] or dev["role"] not in roles:
      continue
    if site_filter_set and dev["site"] not in site_filter_set:
      continue
    if dev.get("planned") == "yes":
      planned[dev["hostname"]] = dev
    else:
      expected[dev["hostname"]] = dev

  missing = sorted(h for h in expected if h not in vms)
  built   = sorted(h for h in expected if h in vms)
  not_yet = sorted(planned.keys())
  extra   = sorted(
    h for h in vms
    if h not in expected and h not in planned
    and (not site_filter_set or (len(h) >= 9 and h[6:9] in site_filter_set))
  )

  for h in built:
    status("Built", f"{h} (node {vms[h]['node']}, VMID {vms[h]['vmid']})")
  for h in missing:
    d = expected[h]
    status("Missing", f"{h} -- expected ({d['role']}, {d['full_ip'] or 'no IP'}) "
                       f"but no matching Proxmox VM found")
  for h in not_yet:
    status("Planned", f"{h} -- new-site boilerplate, not built yet (by design)")
  for h in extra:
    status("Extra", f"{h} -- real Proxmox VM (node {vms[h]['node']}, VMID "
                     f"{vms[h]['vmid']}) not in devices.csv's VM-capable set")

  print()
  print(f"{C.GREEN}[+] {len(built)} built{C.RESET}  "
        f"{C.ORANGE}[!] {len(missing)} missing{C.RESET}  "
        f"{C.YELLOW}[~] {len(not_yet)} planned{C.RESET}  "
        f"{C.VIOLET}[?] {len(extra)} unexpected{C.RESET}")

  return missing, extra


# =============================================================================
# FORMATTING HELPERS
# =============================================================================

# Total line width for section headers (including the leading "# ")
_HDR_WIDTH = 78

def _section_header(label):
  """
  Return a centred section header of exactly _HDR_WIDTH visible characters.

    # ──────────────────── Domain Controllers ────────────────────
  """
  inner   = _HDR_WIDTH - 2          # visible chars after "# "
  dashes  = inner - len(label) - 2  # 2 spaces around label
  left    = dashes // 2
  right   = dashes - left
  # Use ASCII hyphens for reliable width -- rendered as ─ is cosmetic only
  return f"# {'─' * left} {label} {'─' * right}"


# =============================================================================
# KNOWN ANCILLARY / SPECIAL-CASE HOSTS
# Stable infrastructure not derivable from the standard suffix map. Derived
# from devices.csv (single source of truth) rather than a hand-maintained
# duplicate list -- a hand-copied version of this previously used the wrong
# subnet for CLD's own LAN devices (192.168.139.x instead of 192.168.69.x,
# the same bug _load_devices()'s CLD_SUBNET_BASE override had -- fixed
# alongside this, 2026-07-08).
# =============================================================================

def _build_known_ancillary():
  """
  (site, ip, hostname, in_ansible, comment) for each known ancillary host, pulled from
  devices.csv via _load_devices(). in_ansible is derived from ConnectionType: ssh/winrm/telnet
  are real Ansible connection methods, snmp/http/none are not (see benarbejde/role_codes.csv's
  Code/ConnectionMethod columns) -- e.g. the provisioning server (ConnectionType=none,
  deliberately not Ansible-managed) is correctly excluded from the generated [ancillary]
  inventory group.
  """
  wanted = [("VRK", "DNS"), ("CLD", "SVR"), ("VRK", "PRV"), ("CLD", "ANS")]
  devices = _load_devices()
  result = []
  for site, role in wanted:
    for dev in devices:
      if dev["site"] == site and dev["role"] == role and dev["full_ip"]:
        in_ansible = dev["connection_type"] in ("ssh", "winrm", "telnet")
        result.append((site, dev["full_ip"], dev["hostname"], in_ansible, dev["notes"]))
        break
  return result

KNOWN_ANCILLARY = _build_known_ancillary()


# =============================================================================
# STATIC HOST MAP
# =============================================================================
# Defines the deterministic IP suffix → (role_prefix, seq, include_in_ansible)
# for every known static address in each /24 site subnet.
#
# Format: suffix: (hostname_prefix, sequence_number, in_ansible)
#   hostname_prefix  e.g. "EXARTR", "EXAFWL"
#   sequence_number  e.g. 1, 2, 3 -- becomes the NNN in the hostname
#   in_ansible       True = include in Ansible inventory
#
# Ordering note: EXARTR (.1) is unmanaged hardware -- included in both
# hosts and Ansible for reference but flagged with ansible_connection=local
# so Ansible does not try to SSH to it.

SUFFIX_MAP = {
  1:   ("EXARTR", 1, True),   # hardware router/gateway (Cisco etc) -- unmanaged
  2:   ("EXARAC", 1, True),   # BMC pool slot 1 (DRAC/iLO/RAC emulator)
  3:   ("EXARAC", 2, True),   # BMC pool slot 2
  4:   ("EXARAC", 3, True),   # BMC pool slot 3
  5:   ("EXAPVE", 1, True),   # Proxmox VE node 1
  6:   ("EXAPVE", 2, True),   # Proxmox VE node 2
  7:   ("EXAPVE", 3, True),   # Proxmox VE node 3
  10:  ("EXADCS", 1, True),   # Domain Controller primary
  11:  ("EXADCS", 2, True),   # Domain Controller secondary
  12:  ("EXARRY", 1, True),   # Rudder Relay (or Rudder Server for CLD -- handled below)
  48:  ("EXASBC", 1, True),   # VOIP SBC (or PBX for CLD -- handled below)
  250: ("EXASWI", 1, True),   # Switch 1
  251: ("EXASWI", 2, True),   # Switch 2
  252: ("EXASWI", 3, True),   # Switch 3
  253: ("EXAFWL", 1, True),   # Firewall (our Debian FWL node)
}

# Roles that are unmanaged hardware -- present in Ansible inventory but
# with ansible_connection=local so Ansible does not attempt SSH
UNMANAGED_ROLES = {"EXARTR", "EXASWI", "EXARAC"}


def _site_hosts(site_code, site_data):
  """
  Generate all static hostname→IP pairs for a given site.

  Returns a list of (ip, hostname, role_prefix, in_ansible) tuples.
  Skips BRD (legacy alias -- BER covers it).
  Handles CLD special case: .48 is EXAPBXCLD001, not EXASBC.
  """
  if "legacy alias" in site_data.get("city", "").lower():
    return []

  subnet_base = site_data["subnet"]
  if not subnet_base or subnet_base == "N/A":
    return []

  # Extract 192.168.X from the /24 string
  parts = subnet_base.split(".")
  base  = f"{parts[0]}.{parts[1]}.{parts[2]}"

  hosts = []
  for suffix, (prefix, seq, in_ansible) in SUFFIX_MAP.items():
    ip = f"{base}.{suffix}"
    # CLD special cases: .12 is Rudder Server (not Relay); .48 is PBX (not SBC)
    if suffix == 12 and site_code == "CLD":
      hostname = "EXARUDCLD001"
    elif suffix == 48 and site_code == "CLD":
      hostname = "EXAPBXCLD001"
    else:
      hostname = f"{prefix}{site_code}{seq:03d}"
    hosts.append((ip, hostname, prefix, in_ansible))

  return hosts


def generate_hosts(output_path=None, sites_csv=None, _extra_hosts=None):
  if _extra_hosts is None: _extra_hosts = []
  """
  Generate an /etc/hosts file from sites.csv.

  Format:
    - Header comment block
    - One section per role prefix (EXAFWL, EXADCS, EXAPVE etc.)
    - Within each role section, sites sorted by subnet octet descending
      (higher octet number = higher up in the file)
    - Loopback entries preserved at top

  Args:
    output_path: write to file if given, else print to stdout
    sites_csv:   override path to sites.csv
  """
  sites = _load_sites(sites_csv)

  # Build full host list grouped by role prefix
  # role → list of (octet, ip, hostname)
  from collections import defaultdict
  by_role = defaultdict(list)

  for code, data in sites.items():
    if "legacy alias" in data.get("city", "").lower():
      continue
    octet = data.get("octet")
    if not octet:
      continue
    for ip, hostname, prefix, _ in _site_hosts(code, data):
      by_role[prefix].append((octet, ip, hostname))

  # Sort each role group by octet descending
  for prefix in by_role:
    by_role[prefix].sort(key=lambda x: x[0], reverse=False)

  # Role display order
  role_order = [
    "EXAFWL", "EXARTR", "EXADCS", "EXAPVE",
    "EXARAC", "EXASWI", "EXASBC", "EXAPBX",
  ]
  # Any roles not in the explicit order go at the end alphabetically
  extra = sorted(r for r in by_role if r not in role_order)
  ordered_roles = [r for r in role_order if r in by_role] + extra

  lines = []
  lines.append("# ============================================================")
  lines.append("# /etc/hosts -- Example Music Limited")
  lines.append("# Generated by site-inventory-audit.py --generate-hosts")
  lines.append("# Source: sites.csv (single source of truth)")
  lines.append("#")
  lines.append("# Sorted by role, within each role by subnet octet descending")
  lines.append("# (higher octet = higher in file, e.g. .224 ABD before .41 CLY)")
  lines.append("#")
  lines.append("# This file is a SUPPLEMENT to DNS, not a replacement.")
  lines.append("# Regenerate with: site-inventory-audit.py --generate-hosts")
  lines.append("# ============================================================")
  lines.append("")
  lines.append("127.0.0.1   localhost")
  lines.append("127.0.1.1   $(hostname -f) $(hostname -s)")
  lines.append("::1         localhost ip6-localhost ip6-loopback")
  lines.append("ff02::1     ip6-allnodes")
  lines.append("ff02::2     ip6-allrouters")
  lines.append("")

  for prefix in ordered_roles:
    entries = by_role[prefix]
    if not entries:
      continue
    # Role label -- derive a human description
    role_labels = {
      "EXAFWL": "Firewalls (Debian FWL nodes)",
      "EXARTR": "Routers / hardware gateways (unmanaged)",
      "EXADCS": "Domain Controllers",
      "EXAPVE": "Proxmox VE nodes",
      "EXARAC": "BMC / RAC (iDRAC, iLO, RAC emulators)",
      "EXASWI": "Switches (unmanaged)",
      "EXASBC": "VOIP SBC nodes",
      "EXAPBX": "PBX (CLD)",
    }
    label = role_labels.get(prefix, prefix)
    lines.append(_section_header(label))
    for octet, ip, hostname in entries:
      fqdn = f"{hostname.lower()}.{EXA_DOMAIN}"
      lines.append(f"{ip:<18} {fqdn:<45} {hostname.lower()}")
    lines.append("")

  # ── Known ancillary hosts (hardcoded stable infrastructure) ─────────────
  lines.append(_section_header("Ancillary / Management Infrastructure"))
  for site, ip, hostname, _, comment in KNOWN_ANCILLARY:
    fqdn = f"{hostname.lower()}.{EXA_DOMAIN}"
    lines.append(f"{ip:<18} {fqdn:<45} {hostname.lower()}  # {comment}")
  lines.append("")

  # ── User-supplied ancillary hosts ────────────────────────────────────────
  if _extra_hosts:
    lines.append(_section_header("Site-Specific Ancillary Hosts"))
    for ip, hostname, comment, active in _extra_hosts:
      fqdn = f"{hostname.lower()}.{EXA_DOMAIN}"
      prefix = "" if active else "# "
      suffix = f"  # {comment}" if comment else ""
      if not active:
        suffix = f"  # UNKNOWN IP -- verify and uncomment{(' -- ' + comment) if comment else ''}"
      lines.append(f"{prefix}{ip:<18} {fqdn:<45} {hostname.lower()}{suffix}")
    lines.append("")

  # ── Miscellaneous / IoT / Specialist devices ─────────────────────────────
  lines.append(_section_header(
    "Miscellaneous Devices (IoT, OT, Specialist -- document manually)"))
  lines.append("# Add site-specific specialist devices below.")
  lines.append("# These will never appear in Ansible but should be documented for network")
  lines.append("# management, monitoring, and troubleshooting.")
  lines.append("# Examples: petrol pumps, vending machines, jukeboxes, payphones, cameras,")
  lines.append("#           badge readers, PLCs, etc.")
  lines.append("#")
  lines.append("# Format:")
  lines.append("#      <ip>                      <fqdn>                  <short>              <description>")
  lines.append(f"# 192.168.41.100   exacofcly001.{EXA_DOMAIN}       exacofcly001  # Internet connected coffee machine in CLY")
  lines.append("")

  output = "\n".join(lines)

  if output_path:
    with open(output_path, "w") as f:
      f.write(output)
    print(f"[+] Hosts file written: {output_path}")
    print(f"    {sum(1 for l in lines if l and not l.startswith('#'))} host entries")
  else:
    print(output)


def generate_inventory(output_path=None, sites_csv=None, _extra_hosts=None):
  if _extra_hosts is None: _extra_hosts = []
  """
  Generate an Ansible inventory (INI format) from sites.csv.

  Groups produced:
    [exafwl]         -- all FWL nodes
    [exadcs]         -- all DC nodes
    [exapve]         -- all PVE nodes
    [exarac]         -- all BMC/RAC nodes
    [exaswi]         -- all switches
    [exasbc]         -- all SBC/PBX nodes
    [exartr]         -- all hardware routers (ansible_connection=local)
    [<ansible_region>]  -- e.g. [uk_site], [dk_site] etc.
    [all:vars]       -- common variables

  Within each group, hosts are sorted by subnet octet descending.
  """
  sites = _load_sites(sites_csv)

  from collections import defaultdict
  # role_lower → list of (octet, hostname, ip, ansible_vars)
  by_role    = defaultdict(list)
  by_region  = defaultdict(list)

  for code, data in sites.items():
    if "legacy alias" in data.get("city", "").lower():
      continue
    octet = data.get("octet")
    if not octet:
      continue
    region = data.get("ansible_region", "ungrouped")

    for ip, hostname, prefix, in_ansible in _site_hosts(code, data):
      if not in_ansible:
        continue
      role_key = prefix.lower()
      host_line = f"{hostname.lower()}.{EXA_DOMAIN}"

      vars_parts = [f"ansible_host={ip}"]
      # Unmanaged hardware -- do not SSH, just record in inventory
      if prefix in UNMANAGED_ROLES:
        vars_parts.append("ansible_connection=local")
        vars_parts.append("# unmanaged hardware")
      # Add site metadata as host vars
      vars_parts.append(f"site={code}")
      vars_parts.append(f"site_subnet={data['subnet']}")

      entry = (octet, host_line, " ".join(vars_parts))
      by_role[role_key].append(entry)
      by_region[region].append((octet, host_line, f"ansible_host={ip}"))

  # Sort all groups by octet descending
  for g in by_role:
    by_role[g].sort(key=lambda x: x[0], reverse=False)
  for g in by_region:
    by_region[g].sort(key=lambda x: x[0], reverse=False)

  role_order = ["exafwl","exartr","exadcs","exapve",
                "exarac","exaswi","exasbc"]
  region_order = sorted(by_region.keys())

  lines = []
  lines.append("# ============================================================")
  lines.append("# Ansible Inventory -- Example Music Limited")
  lines.append("# Generated by site-inventory-audit.py --generate-inventory")
  lines.append("# Source: sites.csv (single source of truth)")
  lines.append("#")
  lines.append("# Groups: by role (exafwl, exadcs etc)")
  lines.append("#         by ansible_region (uk_site, dk_site etc)")
  lines.append("# Sorted by subnet octet ascending within each group")
  lines.append("# ============================================================")
  lines.append("")

  # Role groups
  lines.append(_section_header("Role Groups"))
  extra_roles = sorted(r for r in by_role if r not in role_order)
  for role in role_order + extra_roles:
    entries = by_role.get(role, [])
    if not entries:
      continue
    lines.append(f"[{role}]")
    for _, host_line, vars_str in entries:
      lines.append(f"{host_line}  {vars_str}")
    lines.append("")

  # Region groups
  lines.append(_section_header("Region Groups"))
  for region in region_order:
    entries = by_region[region]
    if not entries:
      continue
    lines.append(f"[{region}]")
    for _, host_line, vars_str in entries:
      lines.append(f"{host_line}  {vars_str}")
    lines.append("")

  # ── Known ancillary hosts ────────────────────────────────────────────────
  lines.append(_section_header("Ancillary / Management Infrastructure"))
  lines.append("[ancillary]")
  for site, ip, hostname, in_ansible, comment in KNOWN_ANCILLARY:
    if in_ansible:
      host_line = f"{hostname.lower()}.{EXA_DOMAIN}"
      lines.append(f"{host_line}  ansible_host={ip} site={site}  # {comment}")
  if _extra_hosts:
    for ip, hostname, comment, active in _extra_hosts:
      host_line = f"{hostname.lower()}.{EXA_DOMAIN}"
      prefix = "" if active else "# "
      note   = f"  # {comment}" if comment else ""
      if not active:
        note = f"  # UNKNOWN IP -- verify and uncomment{(' -- ' + comment) if comment else ''}"
      lines.append(f"{prefix}{host_line}  ansible_host={ip}{note}")
  lines.append("")

  # all:vars
  lines.append(_section_header("Common Variables"))
  lines.append("[all:vars]")
  lines.append("ansible_user=ansible")
  lines.append("ansible_python_interpreter=/usr/bin/python3")
  lines.append(f"domain={EXA_DOMAIN}")
  lines.append("")

  output = "\n".join(lines)

  if output_path:
    with open(output_path, "w") as f:
      f.write(output)
    total = sum(len(v) for v in by_role.values())
    print(f"[+] Ansible inventory written: {output_path}")
    print(f"    {total} host entries across {len(by_role)} role groups")
    print(f"    {len(by_region)} region groups: {', '.join(region_order)}")
  else:
    print(output)


def prompt_ancillary():
  """
  Interactively collect any additional site-specific hosts not in the
  standard suffix map.

  Called during generate_hosts / generate_inventory runs.
  Press Enter at the hostname prompt to finish.

  Returns a list of (ip, hostname, comment, active) tuples where:
    active=False means the IP was unknown -- line is commented out.
  """
  print()
  print(f"\033[96m[?]\033[0m  Additional / ancillary hosts (press Enter to skip):")
  print(     "     Enter any hosts not in the standard suffix map.")
  print(     "     If IP is unknown, leave blank -- the line will be commented out.")
  print()

  extras = []
  while True:
    hostname = input("     Hostname (e.g. EXASVR FAL002) or Enter to finish: ").strip().upper()
    if not hostname:
      break
    # Normalise spaces that might have been typed
    hostname = hostname.replace(" ", "")
    comment  = input(f"     Description for {hostname}: ").strip()
    ip_raw   = input(f"     IP address for {hostname} (Enter if unknown): ").strip()
    if ip_raw:
      active = True
      ip     = ip_raw
    else:
      # Derive subnet from hostname if it follows EXA[ROLE][SITE][NNN] convention
      ip = "?.?.?.?"
      if len(hostname) >= 9:
        site_code = hostname[6:9]
        if site_code in SITES and SITES[site_code].get("octet"):
          octet = SITES[site_code]["octet"]
          ip = f"192.168.{octet}.?"
      active = False
    extras.append((ip, hostname, comment, active))
    print()

  return extras


def main():
  """Program entry point."""

  parser = argparse.ArgumentParser(
    description="Proxmox Environment Audit + Host/Inventory Generator",
    formatter_class=argparse.RawDescriptionHelpFormatter,
    epilog=f"""
Examples:
  # Run full audit against live Proxmox cluster
  %(prog)s --host pve.{EXA_DOMAIN} --user root@pam --inventory hosts.txt

  # Generate /etc/hosts from sites.csv (no Proxmox connection needed)
  %(prog)s --generate-hosts
  %(prog)s --generate-hosts --hosts-out /etc/hosts.d/example-music

  # Generate Ansible inventory from sites.csv
  %(prog)s --generate-inventory
  %(prog)s --generate-inventory --inventory-out /etc/ansible/hosts

  # Generate both at once
  %(prog)s --generate-hosts --generate-inventory

  # Audit + cross-check against generated hosts
  %(prog)s --host pve.{EXA_DOMAIN} --user root@pam \
           --inventory hosts.txt --generate-hosts

  # What's missing from this site's Proxmox vs devices.csv -- no
  # --inventory needed, --check-vms reads live Proxmox state directly
  %(prog)s --host pve-abd.{EXA_DOMAIN} --user root@pam --check-vms --site ABD

  # Same, but ABD's router really is a Proxmox VM here -- include it
  %(prog)s --host pve-abd.{EXA_DOMAIN} --user root@pam \
           --check-vms --site ABD --include-role RTR
""")

  # Proxmox connection (required for audit, not for generation)
  parser.add_argument("--host",      help="Proxmox API host")
  parser.add_argument("--user",      help="Proxmox API user (e.g. root@pam)")
  parser.add_argument("--inventory",
    help="Plain-text hostname-per-line file for validate_hostname()'s own "
         "hostname-format check. Optional -- only that one check needs it; "
         "--check-vms/--check-nic-policy/etc. read live Proxmox state "
         "directly and don't need a file at all.")

  # Generation flags
  parser.add_argument("--generate-hosts",
    action="store_true",
    help="Generate /etc/hosts from sites.csv (or devices.csv if present)")
  parser.add_argument("--hosts-out",
    metavar="FILE", default=None,
    help="Write hosts to FILE (default: hosts.txt when --generate-hosts used)")
  parser.add_argument("--generate-inventory",
    action="store_true",
    help="Generate Ansible inventory (INI) from sites.csv (or devices.csv if present)")
  parser.add_argument("--inventory-out",
    metavar="FILE", default=None,
    help="Write inventory to FILE (default: inventory.txt when --generate-inventory used)")
  parser.add_argument("--sites-csv",
    metavar="FILE",
    help="Override path to sites.csv")
  parser.add_argument("--devices-csv",
    metavar="FILE",
    help="Override path to devices.csv (single source of truth for all devices). "
         "If not specified, the script searches the same locations as sites.csv.")
  parser.add_argument("--validate-devices",
    action="store_true",
    help="Validate devices.csv against sites.csv -- check site codes, hostname "
         "patterns, duplicate IPs, DHCP pool conflicts, convention mismatches. "
         "CLD/FRD rows bypass convention checks (cloud_site-family black swan).")
  parser.add_argument("--check-vms",
    action="store_true",
    help="Compare devices.csv's VM-capable rows (see VM_CAPABLE_ROLES) against "
         "real Proxmox VMs and report built/missing/planned/unexpected. Runs "
         "as part of audit mode (needs --host/--user/--inventory like the "
         "rest of it).")
  parser.add_argument("--site",
    metavar="CODE[,CODE...]",
    help="Restrict --check-vms to these site code(s) (comma-separated). "
         "Strongly recommended -- see check_missing_vms()'s own docstring.")
  parser.add_argument("--include-role",
    metavar="TYPE", action="append", default=[],
    help="Add a devices.csv Type to --check-vms's VM-capable set for this "
         "run (e.g. --include-role RTR for ABD/FAL, where the router really "
         "is a Proxmox VM). Repeatable.")

  args = parser.parse_args()

  # Load devices.csv if available (used by generation modes and --validate-devices)
  devices = _load_devices(args.devices_csv if hasattr(args, 'devices_csv') else None)
  if devices:
    print(f"[*] Loaded {len(devices)} device rows from devices.csv")
  else:
    print("[*] devices.csv not found -- generation will use SUFFIX_MAP derivation")

  # --validate-devices standalone mode
  if hasattr(args, 'validate_devices') and args.validate_devices:
    if not devices:
      print(f"{C.RED}[ERROR] --validate-devices requires devices.csv{C.RESET}")
      sys.exit(1)
    print_device_validation(devices)
    if not (args.generate_hosts or args.generate_inventory or args.host):
      return

  # Handle generation modes (no Proxmox connection needed)
  extra_hosts = []
  if args.generate_hosts or args.generate_inventory:
    extra_hosts = prompt_ancillary()

  if args.generate_hosts:
    hosts_out = args.hosts_out if args.hosts_out else "hosts.txt"
    generate_hosts(output_path=hosts_out, sites_csv=args.sites_csv,
                   _extra_hosts=extra_hosts)

  if args.generate_inventory:
    inv_out = args.inventory_out if args.inventory_out else "inventory.txt"
    generate_inventory(output_path=inv_out, sites_csv=args.sites_csv,
                       _extra_hosts=extra_hosts)

  # If either generation flag was given but no audit requested, we are done
  if (args.generate_hosts or args.generate_inventory) and not args.host:
    return

  # Audit mode requires --host, --user. --inventory is only actually
  # consumed by validate_hostname() below -- --check-vms-only runs (no
  # --inventory given) skip it rather than demanding a file nothing else
  # in this run needs (2026-12-03, live failure: a plain `--check-vms --site
  # ABD` run with no real hosts.txt on disk hard-errored on this before ever
  # reaching the actual check).
  if not args.host:
    parser.error("--host is required for audit mode")
  if not args.user:
    parser.error("--user is required for audit mode")

  args.password = getpass.getpass(f"Password for {args.user}: ")

  proxmox = connect(args)
  vms     = get_vms(proxmox)

  if args.inventory:
    with open(args.inventory) as f:
      inventory = [
        line.strip()
        for line in f
        if line.strip() and not line.startswith("[")
      ]
    validate_hostname(inventory)
  else:
    print(f"{C.YELLOW}[*] --inventory not given -- skipping "
          f"validate_hostname(){C.RESET}")

  check_nic_policy(vms)
  check_pool(vms)
  check_backup(vms)

  if args.check_vms:
    if not devices:
      print(f"{C.RED}[ERROR] --check-vms requires devices.csv{C.RESET}")
      sys.exit(1)
    roles = VM_CAPABLE_ROLES | {r.strip().upper() for r in args.include_role}
    check_missing_vms(devices, vms, site_filter=args.site, roles=roles)


if __name__ == "__main__":
  main()

