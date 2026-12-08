# Stromnetz Graz Smart Meter for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/docs/faq/custom_repositories)
[![Validate](https://github.com/mgorfer/ha-stromnetz-graz-smartmeter/actions/workflows/validate.yml/badge.svg)](https://github.com/mgorfer/ha-stromnetz-graz-smartmeter/actions/workflows/validate.yml)

Smart-meter data from the **Stromnetz Graz** web portal (webportal.stromnetz-graz.at) in Home Assistant:
hourly consumption for the **Energy dashboard**, daily and monthly totals, and the **highest 15-minute
power** (the basis of Austria's planned power-based grid fee).

A lean rewrite of [dreautall/ha-stromnetzgraz](https://github.com/dreautall/ha-stromnetzgraz) under the
same domain, so existing installations keep their entities and history (see [Migration](#migration-from-dreautallha-stromnetzgraz)).

> Deutsch: siehe [Kurzbeschreibung auf Deutsch](#kurzbeschreibung-auf-deutsch) unten.

## Features

- **Energy dashboard ready:** imports hourly consumption as long-term statistics
  (`stromnetzgraz:energy_consumption_<meter point id>`), including the full history the portal offers.
- **15-minute peak power:** highest 15-min power per hour as statistics
  (`stromnetzgraz:peak_power_<meter point id>`), plus sensors for the peak of the current month and year
  with the exact quarter hour.
- **Daily / monthly sensors:** consumption yesterday and this month, latest 15-min value, "data available until".
- **Meter reading** sensor (`total_increasing`): the real reading when the portal provides one, otherwise
  calibrated from a bill reading (see [Options](#options-meter-reading-calibration)).
- **Diagnostics:** smart-meter data level (15-min / daily / none) and customer-interface state.
- **Efficient:** polls every 6 hours and only fetches new data (plus 3 days to pick up corrections);
  no extra Python dependencies, uses Home Assistant's shared HTTP session.
- Handles accounts the original integration could not (portal returns no valid absolute meter
  readings, `readingsAvailableSince` not on a full hour — upstream issue #31, gaps longer than 30 days).

## Requirements

- Home Assistant **2025.11** or newer.
- A Stromnetz Graz web-portal account with a smart meter. For 15-minute values the meter's data level
  must be *"Viertelstundenwerte"* (OptIn); with daily values (OptMiddle) consumption works but peaks
  are not available.

## Installation

### HACS (recommended)

1. HACS → ⋮ (top right) → **Custom repositories**
2. Repository: `https://github.com/mgorfer/ha-stromnetz-graz-smartmeter`, type: **Integration** → Add
3. Search for **Stromnetz Graz Smart Meter** in HACS → **Download**
4. Restart Home Assistant
5. Settings → Devices & services → **Add integration** → *Stromnetz Graz Smart Meter* → enter your web-portal e-mail and password

### Manual

Copy `custom_components/stromnetzgraz` into your Home Assistant `config/custom_components/` folder,
restart, then add the integration as above.

## Entities

| Entity | Unit | Description |
|---|---|---|
| Meter reading | kWh | Absolute meter reading (`total_increasing`), real or calibrated |
| Latest 15-min consumption | kWh | Most recent quarter-hour value available in the portal |
| Consumption yesterday | kWh | Local day; attribute `complete` when all quarters are in |
| Consumption this month | kWh | Sum of the current month so far |
| Peak 15-min power this month | kW | Attributes: `interval_start`, `interval_end` |
| Peak 15-min power this year | kW | Attributes: interval of the peak, `monthly_peaks` (all months) |
| Data available until | timestamp | End of the newest quarter hour in the portal (usually ~1 day behind) |
| Smart meter data level | – | `OptIn` (15-min), `OptMiddle` (daily), `OptOut` (diagnostic) |
| Smart meter customer interface | – | `On` / `Off` (diagnostic) |

## Energy dashboard

Settings → Dashboards → Energy → **Add consumption** (electricity grid) → choose the statistic
**"<meter> Consumption"**. Because the portal data is delayed by about a day, today's bar fills in the next day.

Price/cost entities cannot be attached to external statistics in Home Assistant; use a template sensor if
you want costs (consumption sensors × your price).

### Peak power chart

```yaml
type: statistics-graph
title: Highest 15-min power per day
chart_type: bar
period: day        # or: month
days_to_show: 30
stat_types: [max]
entities:
  - entity: stromnetzgraz:peak_power_<meter point id>
```

## Options: meter reading calibration

Some accounts (e.g. after a supplier switch) get valid consumption values but **no valid absolute meter
readings** from the portal. Then the *Meter reading* sensor stays unknown until you calibrate it:
Settings → Devices & services → Stromnetz Graz Smart Meter → **Configure** → enter a meter reading from a bill and the
day it applies to (end of that day). The integration adds the consumption since then. When the portal
delivers real readings, those are used instead.

## Migration from dreautall/ha-stromnetzgraz

This integration uses the same domain (`stromnetzgraz`), the same unique ids for the two existing sensors
and the same consumption statistic id, so entity ids, history and the Energy dashboard continue.

1. HACS → *Stromnetz Graz Integration* (dreautall) → ⋮ → **Remove** (do **not** delete the integration
   under Settings → Devices & services).
2. Add this repository as a custom repository and download it (see [Installation](#hacs-recommended)).
3. Restart Home Assistant. The existing config entry is picked up automatically.
4. If *Meter reading* is unknown afterwards, set the [calibration](#options-meter-reading-calibration).

## How it works

- Endpoints used (read-only): `login`, `getInstallations`, `getMeterReadingMetaData`, `getMeterReading`
  (`interval=QuarterHourly`, `unitOfConsump=KWH`).
- First run: everything since the portal's `readingsAvailableSince` (in 31-day chunks).
  Afterwards: every 6 h from the newest stored value minus 3 days. 15-min power = 15-min kWh × 4.
- Daily totals and monthly peaks are kept in Home Assistant's storage (`.storage/stromnetzgraz.<entry>`).
- Statistics are written as external statistics; the running sum continues from the last row before the
  imported window, so corrections and gaps never produce negative steps.

## Privacy

Your portal credentials are stored in Home Assistant's config entry and are only sent to
`webportal.stromnetz-graz.at`. No other services are contacted.

## Limitations

- The portal publishes smart-meter data with a delay of about one day; this is not a live power sensor.
  For live data, the meter's local customer interface (switchable in the portal) plus a hardware reader is needed.
- History is limited to what the portal offers for your meter point (`readingsAvailableSince`).
- This is an unofficial integration based on the web portal's API, which may change without notice.

## Development

```bash
pip install -r requirements_test.txt
pytest -q tests
```

The API client (`api.py`) and the data processing (`processing.py`) have no Home Assistant imports and are unit-tested.

## Credits

Based on the API knowledge of [dreautall/ha-stromnetzgraz](https://github.com/dreautall/ha-stromnetzgraz) (MIT).
Not affiliated with Stromnetz Graz GmbH.

---

## Kurzbeschreibung auf Deutsch

Holt die Smart-Meter-Daten aus dem **Stromnetz-Graz-Webportal** in Home Assistant: stündlicher Verbrauch
für das **Energie-Dashboard**, Tages- und Monatsverbrauch sowie die **höchste 15-Minuten-Leistung**
(Grundlage des geplanten leistungsbezogenen Netzentgelts) pro Monat und Jahr.

**Installation:** HACS → ⋮ → *Benutzerdefinierte Repositories* → `https://github.com/mgorfer/ha-stromnetz-graz-smartmeter`
(Typ *Integration*) → herunterladen → Home Assistant neu starten → *Einstellungen → Geräte & Dienste →
Integration hinzufügen → Stromnetz Graz Smart Meter* → mit den Zugangsdaten des Webportals anmelden.

**Umstieg von dreautall/ha-stromnetzgraz:** gleiche Domain, Entitäten und Verlauf bleiben erhalten.
Alte Version in HACS entfernen (nicht die Integration unter *Geräte & Dienste*), diese installieren, neu starten.

**Kein Zählerstand?** Liefert das Portal keine gültigen Zählerstände (z. B. nach einem Lieferantenwechsel),
unter *Konfigurieren* einen Zählerstand von der Rechnung samt Datum eintragen.

Die Daten kommen etwa einen Tag verzögert aus dem Portal. Inoffizielle Integration, nicht mit der
Stromnetz Graz GmbH verbunden.
