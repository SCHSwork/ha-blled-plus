# BLLED Plus for Home Assistant

Control your [BLLED Plus](https://github.com/SCHSwork/BLLED-Plus) LED controller from Home Assistant: the strip as a light, a switch and a button to dismiss printer errors, sensors, and firmware updates in Home Assistant's own Updates list.

It talks to the controller directly on your home network, over the same connection the controller's status page uses, so changes show up instantly. You don't need Mosquitto or any other add-on, and nothing extra runs on the controller.

## What you get

| | |
|---|---|
| **Light** | The strip: on/off, brightness, and the modes as effects (Follow printer, Work light, Rainbow) |
| **Switch** | Error alert: on while the lights show a printer error, turn it off to dismiss it. Because it's a switch, it shows up in Apple Home (HomeKit Bridge) on its own, like the light |
| **Buttons** | Dismiss error (the lights stop showing the current printer error), Wake lights, Reconnect to printer, Restart |
| **Sensors** | What the strip is showing, printer state, print progress, the printer error with what it means, Wi-Fi signal, last restart reason. Chamber temperature and free memory are there but off by default |
| **Binary sensors** | Door open, printer problem, printer connection |
| **Update** | New BLLED Plus firmware shows in Settings → Updates and installs from there. The controller downloads it from GitHub and checks its signature itself |
| **Sidebar tab** | The controller's own pages (status, all settings, updates, backups, the log) in a **BLLED Plus** tab in the sidebar, for administrators |

If you also use the [Bambu Lab integration](https://github.com/greghesp/ha-bambulab), the controller shows up linked to its printer.

## Requirements

- BLLED Plus **2.8.50 or newer** on the controller (update it from the controller's update page). The sidebar tab needs **2.8.53 or newer**
- Home Assistant 2025.2 or newer
- **Error alert** and **Dismiss error** need the full edition. Lite controllers get everything else.

## Install

**Home Assistant 2026.11 or newer** (HACS is built in as the Marketplace):
1. Open **Settings → Marketplace** and choose to add a repository by link (you'll be asked to connect GitHub the first time).
2. Add `https://github.com/SCHSwork/ha-blled-plus` as an **Integration**.
3. Install **BLLED Plus** and restart Home Assistant.

**Older Home Assistant with HACS:**
1. Open **HACS** → the three dots → **Custom repositories**.
2. Add `https://github.com/SCHSwork/ha-blled-plus` with the type **Integration**.
3. Find **BLLED Plus** in HACS, download it, and restart Home Assistant.

**Then:** full-edition controllers are found automatically: go to **Settings → Devices & services** and tap **Add** on BLLED Plus. Otherwise tap **Add integration**, search for **BLLED Plus**, and enter the controller's address (`blled.local`, or its number like `192.168.1.42`). If you set a login on the controller, enter the same username and password.

## Away from home

Everything works through the Home Assistant app wherever Home Assistant itself is reachable (Nabu Casa or your own remote access). The controller is never opened to the internet: only Home Assistant talks to it, on your home network.

## Notes

- **Off** sets the strip's brightness to 0 on the controller. **On** goes back to the brightness it had.
- **Wake lights** brings the strip back if the idle timer turned it off.
- The full settings (colors per print stage, door behavior, quiet hours, notifications) are on the controller's own pages: open the **BLLED Plus** tab in the sidebar. With more than one controller, pick one at the top.

## The sidebar tab and security

The tab shows the controller's pages through Home Assistant, so they work away from home too, and the controller still never faces the internet.

- Only administrators see the tab or can open it.
- Opening the tab gets a private link from Home Assistant. It stops working after 2 hours unused, after a day at most, or as soon as that user is no longer an administrator. Restarting Home Assistant ends all of them.
- The controller's pages run sandboxed: they can't see your Home Assistant login or anything else in Home Assistant.
- If the controller has a login, Home Assistant adds it itself. Your browser never gets it.

## License

Same license as BLLED Plus and the original BLLEDController: see [LICENSE](LICENSE). The list of entities was inspired by kedube's [ha-blled-controller](https://github.com/kedube/ha-blled-controller) firmware fork.
