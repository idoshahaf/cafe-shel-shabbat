# Cafe Shel Shabbat

The ESP8266 runs the MicroPython application in `device/`. The scripts in
`pc/` prepare and upload it. The dashboard is at
[http://cafe-shel-shabbat.local/](http://cafe-shel-shabbat.local/).

After joining a saved network, the ESP leaves its setup access point off
so multicast name lookups work on that network. If the ESP cannot connect
or loses its connection, join `cafe-shel-shabbat` and open
[http://192.168.4.1/](http://192.168.4.1/) to configure Wi-Fi.

To change networks while connected, use **Wi-Fi → Enable setup access point**.
While setup is active, the `.local` name may stop resolving. Use the IP
shown under **Wi-Fi** on the original network. Setup closes after five
minutes without a setup client if the ESP is connected to a saved network.

### Using the phone that provides the hotspot

If the laptop can open `cafe-shel-shabbat.local` but the hotspot phone
cannot, expand **Wi-Fi** on the laptop and copy the controller's current
IP address. On the phone, open `http://<IP address>/` or enter that address
under **Controller** in the installed app. Check the address again if the
hotspot restarts. The setup address `192.168.4.1` only applies when joined
directly to the ESP.

[Android's DNS resolver](https://source.android.com/docs/core/ota/modular-system/dns-resolver#mdns-local-resolution)
excludes mobile data and VPN connections from `.local` discovery. A phone
sharing mobile data can still reach a hotspot client by IP.

## Add the dashboard to your home screen

1. Open [Cafe Shel Shabbat](https://idoshahaf.github.io/cafe-shel-shabbat/)
   in Chrome on your phone. The first load needs internet access.
2. Choose **Install Cafe Shel Shabbat** or **Add to Home Screen**.
3. Open the app, enter your ESP's private IPv4 address or `cafe-shel-shabbat.local`,
   and tap **Connect**. Allow local network access when prompted.

The app remembers the address on this device. Expand **Controller** to
change it or check offline availability. Once cached, the interface can
reopen without internet. The browser can still clear its storage.
Schedules, network credentials and clock settings stay on the ESP.
The app always contacts it directly for current data and never queues writes.
Both dashboards refresh every 15 seconds while visible and when reopened.

If the ESP couldn't get internet time, either dashboard automatically sets
an unset clock from your phone or computer when it connects. It also checks
for clock loss after a restart. This leaves the saved UTC offset and schedule
unchanged. To retry or correct a running clock, use **Machine & clock →
Sync clock from this browser**.

If the browser blocks [local network access](https://developer.chrome.com/release-notes/142),
open the ESP's HTTP dashboard directly on your home Wi-Fi. Use this local
dashboard on the setup access point to save or forget Wi-Fi credentials.

## Publish the hosted app

Run `make publish-pages` with push access to the repository. It publishes
only the static files listed in `pc/pages.py` to the root of the `gh-pages`
branch. Each change updates the service worker's cache version. Close old
app windows to let the new worker activate. Firmware updates are separate.

For a fork, configure GitHub Pages to publish the root of `gh-pages`.
Change `APP_ORIGIN` in `device/http_io.py` and the install link in
`device/index.html`, then update your ESP. The browser grants access by
origin, so all projects on that same hostname share the permission.
Keep the ESP on a trusted private network.

## Status LED

Choose **Machine & clock → Status LED** and save. With a single-color LED, a slow blink means startup,
steady light means the scheduler is ready, and a fast blink means it is blocked.
The dashboard shows the reason. The ESP can run offline with a valid
clock. Having no enabled rules is a normal idle state.

Use the onboard LED, turn it off, or connect an external LED with a series
resistor. D5, D6 and D7 drive high with the LED returning to GND. D3 drives
low with the LED supplied from 3.3 V. [GPIO0 must be high at reset](https://docs.espressif.com/projects/esptool/en/latest/esp8266/advanced-topics/boot-mode-selection.html)
for normal startup. D1 and D2 stay reserved for the drink buttons.

### One WS2812B RGB pixel

The bundled ESP8266 firmware includes [WS2812 support](https://docs.micropython.org/en/latest/esp8266/tutorial/neopixel.html).
Select **WS2812B · D5 · GPIO14** after wiring the pixel. D6 (GPIO12) and
D7 (GPIO13) are also available. Existing LED settings stay in effect until you save.

| Light | Meaning |
| --- | --- |
| Fading yellow | Starting up, including Wi-Fi and time sync |
| Steady green | Ready |
| Fading green | From the start of the wake press through warm-up and the end of the drink press |
| Fading red | Clock unset. Open the dashboard to sync from your browser |
| Steady red | Other scheduling blocker or application failure |

Each fade takes about two seconds from full brightness to off and back.
The animation can pause briefly while the ESP is busy. The green fade tracks
the controller's button presses. The machine provides no feedback about extraction.

Wire with power disconnected. The ESP sends 3.3 V logic, which a 5 V pixel
may not reliably recognize. For a **14-pin 74AHCT125** use the following connections.

| Connection | Destination |
| --- | --- |
| Regulated +5 V | WS2812B VDD and shifter VCC (14) |
| Supply ground | ESP GND, WS2812B GND, shifter GND (7) and active-low 1OE (1) |
| ESP D5 (GPIO14) | Shifter 1A (2) |
| Shifter 1Y (3) | 330 Ω resistor near the pixel, then DIN |
| Pixel DOUT | Leave open |

Keep 5 V off the ESP GPIOs and 3V3 pin. Tie unused shifter inputs to defined
levels and put a 100 nF bypass capacitor across its supply pins. With a large
external supply, add 500–1000 µF rated at least 6.3 V across the pixel supply,
observing polarity. See the [TI pinout](https://www.ti.com/lit/ds/symlink/sn74ahct125.pdf)
and [Adafruit wiring guide](https://learn.adafruit.com/adafruit-neopixel-uberguide/best-practices).

## Update over Wi-Fi

When upgrading a board that predates compressed dashboard support, run
`make upload-wifi FILES=ota.py` first so the receiver accepts `index.html.gz`.
Then run a full update to install the matching HTTP server and dashboard.
Both USB and Wi-Fi uploads generate the gzip copy whenever you include
`index.html`. The ESP streams it to browsers that accept gzip and keeps
the original HTML for other clients.

From the repo root, on the same network as a provisioned board, run

```sh
make upload-wifi
```

If the hostname doesn't resolve, use the board's IP address. To update just
the dashboard, select a single file.

```sh
make upload-wifi HOST=10.0.0.3
make upload-wifi FILES=index.html
```

The command checks the board's key, uploads application files, waits for the
board to restart, and checks the dashboard API. The board rejects updates
during a scheduled warm-up. Allow time for the reboot before the next rule.
An interrupted transfer leaves the live files in place. Retry the command to
start a fresh transfer. A verified update interrupted during installation
resumes on boot. Use USB to recover if a code change prevents startup.

Uploads use HMAC-SHA256 with a single-use challenge. HTTP carries application
files in plaintext, so use a trusted network and keep secrets out of source
files. The uploader excludes the AP password and upload key. Saved Wi-Fi
networks and brew rules remain on the device.

## First setup or recovery over USB

Install the PC tools with [uv](https://docs.astral.sh/uv/), then connect a board
running the bundled MicroPython version and run

```sh
uv venv
uv pip install -r requirements.txt
make upload PORT=/dev/ttyUSB0
```

Adjust the serial port as needed. The USB upload provisions the device with
`wifi-secrets.txt` and a separate random 32-byte `upload.key`. Both files are
ignored by Git. `make secrets` creates either file if missing. Keep the key
private and backed up. If lost, run a full USB upload to provision a new key.
Use USB for changes to either secret or to the MicroPython firmware itself.
`make flash` erases the board, including saved settings.

When adding a new application module, update the Makefile and the file list
in `device/ota.py`. Deploy the updated receiver first with
`make upload-wifi FILES=ota.py`, then upload the full application.

Run the wireless upload tests with `.venv/bin/python -m unittest discover -s tests`.
