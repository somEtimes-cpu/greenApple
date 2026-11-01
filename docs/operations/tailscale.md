# Private access through Tailscale (PEI-091)

Use the [XPS deployment runbook](xps-deploy.md) first. Keep the shipped proxy
publication at `127.0.0.1:8080`; backend/frontend, PostgreSQL, Redis and MinIO have
no published ports. Tailscale is an additional network boundary, never app login.

1. Install current stable Tailscale on Ubuntu from the
   [official Linux instructions](https://tailscale.com/download/linux), enable its
   systemd service, then run `sudo tailscale up`. Install the official Tailscale
   apps on the phone and Mac and sign in to the same owner's tailnet.
2. In the Tailscale admin DNS settings enable MagicDNS and HTTPS certificates.
   Choose a non-sensitive device name: certificate hostnames appear in public
   certificate-transparency logs even though the service stays private.
3. Confirm the installed CLI before changing it:

   ```sh
   tailscale version
   tailscale serve --help
   sudo tailscale serve --bg --https=443 http://127.0.0.1:8080
   tailscale serve status
   ```

   This is the current Serve CLI form (Tailscale 1.52+), based on documented CLI
   knowledge ([Serve reference](https://tailscale.com/kb/1242/tailscale-serve));
   it was not queried live in this task. Verify the installed version's
   help if it differs; do not guess or fall back to Funnel. `--bg` persists the
   configuration across daemon/host restart. Serve obtains and renews HTTPS
   certificates for `https://<host>.<tailnet>.ts.net`; use the exact URL in status.
   Caddy remains HTTP behind Serve. No router port forwarding, public ACME,
   self-signed certificates, or permanent public evidence URLs are needed.
4. Restrict access with a Tailscale policy grant. For a personal tailnet a narrow
   example is below; substitute the **exact** owner's phone/Mac Tailscale IPs and
   tag only the XPS. Add IPv6 addresses if those clients use IPv6.

   ```json
   {
     "tagOwners": { "tag:pei": ["owner@example.com"] },
     "grants": [{
       "src": ["100.101.102.10", "100.101.102.11"],
       "dst": ["tag:pei"],
       "ip": ["tcp:443"]
     }]
   }
   ```

   This is a suggestion to merge in the admin policy editor, not a whole-tailnet
   replacement. Grants/ACLs are additive: remove any broader rule allowing other
   devices to this XPS. An owner-email source allows *all* that owner's devices;
   exact device IPs give the requested narrower scope. Retired/replaced devices
   require updating the policy. Preserve a deliberate management/SSH rule and
   test allowed and denied devices in the policy editor before saving. Keep the
   host firewall enabled; Docker publishing is checked separately below.
5. On the XPS run `bash scripts/check-exposure.sh` as an operator with Docker
   access (or `sudo bash scripts/check-exposure.sh`). It calls `ss -ltnp`, with
   `lsof -nP -iTCP -sTCP:LISTEN` as fallback, and prints normalized listening
   addresses/ports without process arguments. It checks exact addresses from
   `tailscale ip -4/-6` and the `pei-prod` Docker publications, so DNAT cannot hide
   an unsafe application publish. Missing tooling/Docker access/port 8080
   publication or malformed inventory fails closed. No env file is read.
6. On the phone turn Wi-Fi **off**, leave Tailscale **on**, visit the Serve HTTPS
   URL, sign in, upload the synthetic receipt, and open its evidence. Then test
   access from a device excluded by the policy; it must be denied. Record these
   results and repeat after a host reboot. Configure auth per [auth.md](auth.md)
   and run [smoke.md](smoke.md).

Expected fixture example (host sockets vary):

```text
LISTEN [127.0.0.1]:8080
LISTEN [100.101.102.103]:443
PASS proxy publication on loopback or assigned Tailscale address only
PASS application containers have no other published ports
PASS 5432/6379/9000/9001 have no non-loopback TCP listeners
```

The checker audits PEI's fixed ports (3000/8000/8080, 80/443 and
5432/6379/9000/9001) and all publications of `pei-prod`. Other host listeners are
listed for operator review; SSH/DNS are not treated as app ports. This is not an
Internet scan, firewall audit or inventory of unrelated Docker projects. Keep
other projects off this host or audit their publications separately. Custom proxy
ports require an intentional checker change; they must not silently pass.

Rollback access without changing data: `sudo tailscale serve --https=443 off`.
Confirm `tailscale serve status`; do not reset unrelated Serve entries or enable
Funnel. Restore the previous reviewed policy if necessary. This bundle adds no
schema/data migration; image rollback follows the XPS runbook.
