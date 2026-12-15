# Flashing guide: ESP32 board and Wokwi

The firmware in `firmware/` is the shared C++ core (`core/`) behind two NDJSON loops:
- WiFi TCP on port 4242, announced over mDNS as `elevcore.local`, when the network comes up within 10 s;
- USB serial at 115200 baud, which always runs and is the fallback.

On serial the board also prints status lines such as `elevcore: tcp 192.168.43.20:4242`. These lines are not JSON, so the PC side skips them.

Design: ADR-0012, DESIGN §2 and §10. Protocol: `schemas/protocol.schema.json`.

## 1. What you need
- An ESP32 DevKit (WROOM-32) and a USB **data** cable.
- On Windows, the board's USB driver (CP210x or CH340, printed on the chip next to the USB port).
- A **2.4 GHz** phone hotspot that both the PC and the board join. Campus WiFi does not work.
- The repository at an ASCII-only path (`C:\dev\I2SE-Ex3-SmartElevator`), because PlatformIO breaks on other paths.
- `pip install -e ".[dev,hw]"`, which adds PlatformIO.

## 2. WiFi credentials
1. Copy `firmware/include/secrets.example.h` to `firmware/include/secrets.h`.
2. Fill in the hotspot's name and password.

`secrets.h` is git-ignored: never commit it, and never paste its contents anywhere. Without it the firmware still builds, and the board runs the serial loop only.

## 3. Real board
1. Flash: run `scripts\flash.bat COM5` (Linux/macOS: `scripts/flash.sh /dev/ttyUSB0`). This runs `pio run -e esp32dev -t upload`.
2. Watch the boot: `pio device monitor -d firmware`, then press EN on the board. Expect `elevcore: core_hash ...`, then the TCP address, or `serial loop only`. Close the monitor afterwards, because it holds the COM port.
3. Check the link: `elevsim board ping serial:COM5` and `elevsim board ping tcp:elevcore.local`. If mDNS does not resolve, use the IP from the boot line.
   - Both must report `core_hash matches core/`. If not, the board runs other core sources: flash again.
4. Run a simulation on the board: `elevsim simulate --config C --requests R --remote tcp:elevcore.local --out results/runs/board`. The summary's `link` section counts board answers, fallbacks and parity mismatches.
5. Parity report, to commit:
   `elevsim parity --config configs/buildings/example.config.json --requests data/requests/example_uniform_150.csv --targets local,serial:COM5,tcp:elevcore.local --out results/parity/board`

## 4. Wokwi (simulated board, no hardware)
1. Install the **Wokwi for VS Code** extension and activate its licence (command `Wokwi: Request a New License`).
2. Build the Wokwi image: `pio run -d firmware -e wokwi`.
   - It joins the simulator's `Wokwi-GUEST` network on channel 6, so no secrets are needed.
   - `firmware/wokwi.toml` points at this build. It forwards `localhost:4242` on the PC to the simulated board's port 4242.
3. In VS Code, run `Wokwi: Select Config File`, choose `firmware/wokwi.toml`, then run `Wokwi: Start Simulator`. The serial monitor in the simulator tab shows `elevcore: tcp ...:4242`.
4. Check the link: `elevsim board ping tcp:localhost:4242`.
5. Parity report, to commit. The simulator runs slower than real time, hence the long timeout:
   `elevsim parity --config configs/buildings/example.config.json --requests data/requests/example_uniform_150.csv --targets local,tcp:localhost:4242 --timeout-ms 10000 --out results/parity/wokwi`

If `board ping` cannot connect while the simulator runs, the port forward is not working. Record the reason in section 6; card C9 then closes on mock and host parity (`results/parity/`).

## 5. Troubleshooting
| Symptom | Fix |
|---|---|
| No COM port appears | Use a data cable (not a charge-only one); install the CP210x/CH340 driver |
| Upload fails with `Failed to connect` | Hold BOOT while the upload starts |
| `serial loop only` with secrets set | The hotspot is 5 GHz, or out of range: switch it to 2.4 GHz |
| `elevcore.local` does not resolve | Use the IP from the boot line; Windows needs Bonjour or a recent build for mDNS |
| Round trips of 100+ ms | Expected over a hotspot. `RemoteAllocator` waits 500 ms, retries once, then falls back to the PC core, and results stay identical |
| `core_hash DIFFERS` | The board runs other core sources: flash again from this commit |

## 6. Run log
- 2026-12-15: both firmware images build (`esp32dev`, `wokwi`), in CI as well. The real board has not arrived yet.
- 2026-12-15, Wokwi for VS Code with `tcp:localhost:4242` forwarded:
  - `board ping` answers with `core_hash matches core/`. The first round trip on a new connection takes about 2.3 s.
  - **Parity, `results/parity/wokwi/`: 126 of 150 calls answered, 0 mismatches.** The median round trip is 284 ms and board compute is about 17 ms. The other 24 calls got no reply within 10 s.
  - **Open:** after a connection closes, the forwarder (VS Code) leaves it in CLOSE_WAIT, and later connections get no reply at all until the simulator restarts.
    - The first two parity attempts sent `configure` before `hello` and got no answer; `elevsim parity` now does the `hello` handshake first.
  - **Cause: the Wokwi port forward, not the firmware.**
    - After a restart, the serial monitor showed only the normal boot lines up to `elevcore: tcp 10.13.37.2:4242`, with no crash or reboot.
    - With that board idle, nine connection attempts on three fresh connections all went the same way: the forwarder accepted the connection, sent nothing, and reset it after 5.0 s, which looks like its own connect timeout to the simulated board.
    - Until the forward is fixed, Wokwi is a demo aid only. Card C9 closes on mock and host parity (`results/parity/`, 0 mismatches), as ROADMAP C9 allows. The real board will be checked in the HW card.
