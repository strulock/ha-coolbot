# CoolBot Pro for Home Assistant

Brings a [CoolBot Pro](https://www.storeitcold.com/) walk-in cooler controller into
Home Assistant. Enter your CoolBot app credentials and each cooler on the account
appears as a device with temperature, set point and alert sensors, plus a
connection sensor that shows when a cooler stops reporting.

**Read-only.** This integration cannot change your set point or any other
setting. There is no code path that writes to a device.

## Entities

One device per CoolBot, each with:

| Entity | Type | Notes |
| --- | --- | --- |
| Room temperature | sensor | full precision, e.g. `57.2 °F` where the app shows `57` |
| Fin temperature | sensor | evaporator fin probe |
| Set point | sensor | the configured target |
| High temperature alert | sensor | the high alert threshold set in the CoolBot app |
| Low temperature alert | sensor | the low alert threshold set in the CoolBot app |
| Temperature alert | binary sensor | on while the room is above the high or below the low alert threshold |
| Connected | binary sensor | on while the cooler is sending live readings; diagnostic |
| Hardware problem | binary sensor | on when the hardware status is anything other than `OK`; diagnostic |
| WiFi signal | sensor | dBm; diagnostic, disabled by default |
| Last reading | sensor | when the cooler last sent a live reading; diagnostic, disabled by default |
| Hardware status | sensor | the CoolBot's own health string, normally `OK` |

The alert thresholds are the ones you set in the CoolBot app, read from the
device. Temperature alert compares each reading against them as it arrives; it
has no delay of its own, so add a `for:` to an automation that should ignore
a brief spike, such as a door left open.

Temperatures are reported in Fahrenheit, which is what the hardware sends. Home
Assistant converts to your preferred unit automatically — the F/C toggle in the
CoolBot app is a local display setting and has no effect here.

## Installation

### Marketplace

CoolBot Pro is in the Home Assistant Marketplace (Home Assistant 2026.11 or
later). Install **CoolBot Pro** from the Marketplace, then add it — no restart
is needed:

[![Add integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=coolbot)

<!-- ha-marketplace:exclude-start -->
### Manual

Copy `custom_components/coolbot` into your Home Assistant `config/custom_components/`
directory, restart, then Settings → Devices & Services → **Add Integration** →
CoolBot Pro.
<!-- ha-marketplace:exclude-end -->

### Setup

The integration asks for two things:

| Field | Description |
| --- | --- |
| **Email** | The email address of your CoolBot Pro account — the same one you use in the CoolBot app. |
| **Password** | The password for that account. |

Credentials are verified against the CoolBot service before the entry is
created. To change them later, use **Reconfigure** on the integration entry; if
the password stops working, Home Assistant will prompt for it automatically.

## Removal

1. Settings → Devices & Services → **CoolBot Pro** → ⋮ → **Delete**, which
   closes the connection and removes all entities.
2. Uninstall **CoolBot Pro** from the Marketplace; Home Assistant raises a
   repair with a restart button to finish. For a manual install, delete
   `config/custom_components/coolbot` instead and restart.

Nothing is left behind: the integration stores only the config entry it just
deleted, and nothing on the CoolBot account is ever modified.

If a cooler is removed from your CoolBot account, its device can be deleted
from the device page in Home Assistant once it stops being reported.

## Example automations

Alert when the cooler has been outside the thresholds set in the CoolBot app
for 15 minutes:

```yaml
automation:
  - alias: "Walk-in cooler out of range"
    triggers:
      - trigger: state
        entity_id: binary_sensor.walk_in_cooler_temperature_alert
        to: "on"
        for: "00:15:00"
    actions:
      - action: notify.mobile_app_your_phone
        data:
          message: >
            The walk-in cooler has been out of range for 15 minutes
            ({{ states('sensor.walk_in_cooler_room_temperature') }}°F).
```

Alert when a cooler stops reporting, which is how a dead WiFi link or an
unplugged CoolBot shows up. This is worth having alongside the app's own
notifications, which only work while the app can reach the box:

```yaml
automation:
  - alias: "Walk-in cooler stopped reporting"
    triggers:
      - trigger: state
        entity_id: binary_sensor.walk_in_cooler_connected
        to: "off"
        for: "00:10:00"
    actions:
      - action: notify.mobile_app_your_phone
        data:
          message: "The walk-in cooler has not reported for 10 minutes."
```

Both trigger on a change *to* `on` or `off`, so neither fires while Home
Assistant cannot reach the CoolBot service at all; that shows up as the
entities becoming `unavailable`.

## How it works

The CoolBot app is an Ionic front end over Blynk. There is no documented REST
API; the app opens a WebSocket and exchanges binary Blynk frames. This
integration speaks that protocol directly, holding one connection open per
account and receiving temperature pushes every 12–15 seconds. It does not poll
the service: each reading reaches Home Assistant the moment it arrives. Every 30
seconds the connection is pinged to keep it alive (and reopened if it has
dropped), and every 15 minutes the account is re-read so coolers added or
removed in the app are picked up.

Because the protocol is undocumented, it can change without warning. The
integration fails loudly rather than reporting wrong numbers if that happens:
the entities go unavailable and Home Assistant shows a repair, **The CoolBot
service has changed**, asking you to check for an update. It does not ask for
your password again, since the password is not the problem. The repair clears
itself once the service is understood again.

## Two behaviours worth knowing

**Entities go unavailable when readings go stale.** If a CoolBot loses WiFi, the
cloud keeps serving its last known temperature, so a stale value looks current.
Rather than charting a temperature that has quietly stopped moving, sensors mark
themselves unavailable after two minutes without a push. The same goes for the
first moments after Home Assistant starts: the cloud replays a cached snapshot
on connect that can be minutes old, so measurements stay unavailable until the
first live push. Set point is exempt from both, since a configured target stays
meaningful while the cooler is offline.

**Availability follows live data, not the account's status flag.** The account
profile reports a device status, but it is a snapshot taken at login, and a
CoolBot that reconnects every few minutes gets caught mid-cycle. During
development a run reported `OFFLINE` while simultaneously receiving pushes 0.0
seconds old. Trusting that flag would flap entities for no reason, so a device
actively sending data counts as online.

## Multiple coolers

An account can hold several CoolBots and they all appear as separate devices.

One caveat worth documenting: the cloud keeps **stale readings for unused device
slots**, and they look entirely plausible. On the account this was developed
against, an unused slot served a frozen `82.742 °F` for over an hour, and later
two unused slots both reported `56.570 °F` — a believable cooler temperature for
hardware that did not exist. Deleting the test devices did not clear the streams.

So devices are enumerated from the account profile, never from observed data
streams, and a cooler that has never connected gets no entities at all. Devices
are identified by MAC address, so renaming a CoolBot in the app does not orphan
its history.

## Troubleshooting

Download diagnostics from the device page — it includes each cooler's data age,
whether readings are considered fresh, and the last disconnect time, with
credentials and identifiers redacted.

A cooler that stops reporting while the connection stays up is logged once, as
`Walk-in cooler stopped reporting; last reading 135s ago`, and again when it is
`reporting again`, so the Home Assistant log shows when and how long each
dropout lasted.

If sensors sit unavailable, check the WiFi signal. Below about −80 dBm expect
dropouts; the CoolBot app warns below 15% on its own scale.

## Status

Working. Running continuously in Home Assistant against a single CoolBot Pro,
logging without intervention, on top of `hassfest`, HACS, and unit-test
validation in CI.

Known limits:

- **Multiple coolers are covered by fixtures, not hardware.** Enumeration was
  exercised against real accounts with extra devices added and removed, but never
  against two physically connected CoolBots. If you run more than one, reports are
  welcome.
- **The protocol is undocumented and could change without notice.** CI runs weekly
  so a Home Assistant release that breaks this surfaces here first, but a change on
  the vendor's side would not.
