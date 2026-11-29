# Router sleep and wake

A **status ping does not wake** a sleeping server. Refreshing the Minecraft server
list can return the configured sleeping MOTD; opening and closing a plain TCP
connection does not start the game either. Players need to attempt a connection
from their Minecraft client, or use Mudhut's authorised Wake/Start control.

This conclusion was checked against pinned mc-router
[1.56.0 connection handling](https://github.com/itzg/mc-router/blob/v1.56.0/server/connector.go)
and the rc.2 companion's
[1.56.1 connection handling](https://github.com/itzg/mc-router/blob/v1.56.1/server/connector.go),
alongside the [1.56.0 README](https://github.com/itzg/mc-router/blob/v1.56.0/README.md).
The connector first decodes the handshake. Login state then reads player
information from **Login Start** before selecting/connecting the backend. The
wake branch requires a state beyond status, and the separate status branch serves
the sleeping response. A login-state handshake without Login Start therefore
does not exercise the complete wake trigger. Status connections also leave the
idle timer unchanged unless its explicit status-reset option is enabled.

The rc.2 rehearsal may send a scripted offline-mode handshake plus Login Start to
a throwaway server and observe its container starting. That tests the router's
protocol trigger, not a real client join or account authentication. The final
candidate report records the exact observed outcome; it must not be inferred
from these source checks alone.

A real Minecraft client join, identity proof and successful real-client auto-wake
on login remain **untested owner checks**. An offline-mode protocol probe cannot
establish any of them. Offline mode is used only by the isolated test server;
normal servers retain their configured online-mode policy.
