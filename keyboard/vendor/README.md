# Third-party reference (not part of the MIDI app)

- **[HallJoy](https://github.com/PashOK7/HallJoy)** — shallow clone used to match Attack Shark RY5088 vendor HID (`0xFFFF:0x0002`, 65-byte feature reports). License: **AGPL-3.0**. Our Python reader reimplements the protocol; we do not link or ship HallJoy.

Refresh:

```bash
git clone --depth 1 https://github.com/PashOK7/HallJoy.git HallJoy
```

Key files: `src/HallJoyProject/HallJoy/attackshark_pro_diagnostic.cpp`, `attackshark_pro_diagnostic_model.h`, `attackshark_pro_native_model.h`.
