# Cafe Shel Shabbat

The ESP8266 runs the MicroPython application in `device/`. The scripts in
`pc/` prepare and upload it. The dashboard is at
[http://cafe-shel-shabbat.local/](http://cafe-shel-shabbat.local/).

## Status LED

Choose **Machine & clock → Status LED** and save. A slow blink means startup,
steady light means the scheduler is ready, and a fast blink means it is blocked.
Reload the dashboard to see the reason. The ESP can run offline with a valid
clock. Having no enabled rules is a normal idle state.

Use the onboard LED, turn it off, or connect an external LED with a series
resistor. D5, D6 and D7 drive high with the LED returning to GND. D3 drives
low with the LED supplied from 3.3 V. [GPIO0 must be high at reset](https://docs.espressif.com/projects/esptool/en/latest/esp8266/advanced-topics/boot-mode-selection.html)
for normal startup. D1 and D2 stay reserved for the drink buttons.

## Update over Wi-Fi

When upgrading a board that predates the status LED, run
`make upload-wifi FILES=ota.py` once to allow the new indicator module.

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
