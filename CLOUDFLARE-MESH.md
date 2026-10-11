# iPhone GPS reads over Cloudflare Mesh

Pi node: rider1-pi (pi0805), Mesh IPv4 100.96.0.2.
GPS API: http://100.96.0.2:8766.

The existing argos-gps-api user service listens on 0.0.0.0:8766 and is
enabled at boot. All reads require the existing bearer token stored in
~/.config/argos-gps/api-token. Never commit that token.

The iPhone is enrolled in team argos0823. Argos was updated with a specific
ATS exception and provisioned over paired USB with the endpoint and token.
The one-use provisioning file was consumed by the app.

Active Gateway rule: Argos - administrator GPS reads on rider1-pi
ID: 2aaea0c9-d96e-4c47-989f-24c6be29b480
Priority: 9000, ahead of the Mesh block at 11500.
Matches: the enrolled administrator account, device_client on-ramp,
destination 100.96.0.2 and TCP 8766. This includes both administrator devices
(iPhone and Mac); it is not a single-phone device restriction. Rider accounts
must receive separate policies. SSH and camera ports remain blocked in Mesh.

Tailscale anti-spoof filtering overlaps Cloudflare addresses. The enabled
argos-mesh-gps-firewall system service inserts only this exception before
Tailscale filtering: INPUT interface CloudflareWARP, destination 100.96.0.2/32,
TCP destination port 8766. The script and unit are in network/cloudflare/;
installed copies are /usr/local/sbin/argos-mesh-gps-firewall and
/etc/systemd/system/argos-mesh-gps-firewall.service. The unit restarts with
Tailscale/WARP and reinstalls the rule. A unit restart was verified; no full
Pi reboot was performed.

Verification: from the Mac over Mesh, authenticated /v1/state returned 200
with stored ride data and missing-token requests returned 401. Mesh SSH
returned no SSH banner on IPv4 or IPv6; Tailscale SSH still works. The GPS
logger is inactive and stored data stale; network access is not a live fix.
User confirmed the iPhone Riding screen shows Pi connected / waiting for GPS, verifying end-to-end Mesh reads.

Revoke access: disable the above Gateway allow rule using cf, then run
sudo systemctl disable --now argos-mesh-gps-firewall on this Pi.
Keep Tailscale SSH for administration.
