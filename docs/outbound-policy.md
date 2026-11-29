# Outbound network policy

App-managed downloads, packwiz metadata, server-pack downloads, catalogue requests,
mod inspection, webhooks, browser push and the AI integration use direct connections
to validated IP addresses. Every redirect is checked. HTTPS verifies the original
hostname and certificate chain. Ambient HTTP(S) proxy variables are not used.

The default is public HTTPS on port 443. DNS failures and mixed public/private
answers fail closed. Loopback, private, link-local, metadata, shared-address,
multicast, unspecified and reserved addresses are refused by default. IPv6
translation/tunnel ranges are refused rather than treating an embedded IPv4
destination as public.

A deployment administrator can permit specific internal services with exact origins:

```text
MUDHUT_OUTBOUND_ALLOWLIST=http://ollama.internal:11434,https://packs.internal:8443
```

This environment setting is not editable by server moderators or through pack
metadata. Entries have a scheme, exact hostname and optional port, with no path,
credentials, query, wildcard or fragment. Permissions do not extend to another host
or port reached by a redirect. An explicitly listed origin can reach RFC1918/ULA
or loopback services, including plain HTTP; link-local/metadata and the other
forbidden ranges remain blocked. Add only services you control and intend Mudhut
to reach. An existing local AI or ntfy setup needs this explicit opt-in after upgrade.

The unconditional deny list includes the [AWS IPv6 metadata endpoint](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/instancedata-data-retrieval.html),
the [Google IPv6 metadata endpoint](https://docs.cloud.google.com/compute/docs/metadata/querying-metadata),
and [Azure's platform virtual IP](https://learn.microsoft.com/en-us/azure/virtual-network/what-is-ip-address-168-63-129-16).
These are checked for literal URLs and DNS answers, including allowlisted origins.

For a private HTTPS certificate authority, mount its PEM bundle read-only and set
`MUDHUT_OUTBOUND_CA_FILE` to that path. Certificate validation cannot be disabled.

This policy covers the app's HTTP transports. Minecraft images, Java loaders,
packwiz installers and installed mods run their own network clients inside game
containers. Those are separate execution environments; app transport controls do
not constitute a network firewall for game containers. Only install trusted packs
on a dedicated Docker host. The release verification checklist separately records
which game-side download paths have been exercised.
