# VigilantCam VC-4K2 — User Manual (Sample)

**Model:** VC-4K2 · 4K UHD PoE Network Camera · Fixed Lens
**Document:** UM-VC4K2-2026-03 · Rev. 1.2

> **Sample manual for FOV-extraction testing (issue #779).**
> This is a realistic sample document created to exercise the
> manual → `fov` / `range_ft` extraction path. The lens data below is
> physically consistent: horizontal / vertical / diagonal fields of view
> are all derived from the same sensor size and focal length, so the
> diagonal→horizontal conversion can be verified exactly.

---

## 1. Safety Information

- Install the camera indoors or outdoors in a weatherproof enclosure rated IP66 or higher.
- Do not open the casing. There are no user-serviceable parts inside.
- Use only the supplied 48 V PoE injector or a compliant IEEE 802.3at power source.
- Keep the lens dry before first power-up; condensation inside the housing is normal after transport.

## 2. In the Box

| Item | Qty |
|---|---|
| VC-4K2 camera body | 1 |
| Sunshield / weather cap | 1 |
| Mounting bracket + screws (M4 × 30 mm) | 1 set |
| RJ45 connector cap | 1 |
| Quick-start card | 1 |

## 3. Quick Start

1. Connect the camera to your network with an Ethernet cable (PoE, 48 V).
2. Wait 60 seconds for the status LED to turn solid blue.
3. Open the VigilantCam app, tap **Add device**, and scan the QR code on the base.
4. Set a strong password and enable two-factor authentication.

## 4. Specifications

### 4.1 Image Sensor

| Parameter | Value |
|---|---|
| Sensor type | 1/2.8-inch progressive-scan CMOS |
| Sensor size (active area) | 5.32 mm × 3.00 mm |
| Aspect ratio | 16:9 |
| Resolution | 3840 × 2160 (4K UHD) |
| Minimum illumination | 0.005 lux (color), 0 lux (infrared on) |
| SNR | ≥ 52 dB |

### 4.2 Lens

| Parameter | VC-4K2 (default) | VC-4K2-L4 (optional) |
|---|---|---|
| Focal length | **2.8 mm**, fixed | **4.0 mm**, fixed |
| Aperture | F1.6 | F1.6 |
| Iris | Fixed | Fixed |
| Focus | Fixed, 0.3 m to infinity | Fixed, 0.5 m to infinity |
| **Viewing angle (diagonal)** | **95°** | **74.7°** |
| Viewing angle (horizontal) | 87.1° | 67.2° |
| Viewing angle (vertical) | 56.4° | 41.1° |
| Distortion | ≤ 8% | ≤ 5% |

> **Note on viewing angles.** The headline "viewing angle" printed on the
> box and in most datasheets is the **diagonal** field of view. For
> coverage planning, use the **horizontal** field of view. If a manual
> only lists the diagonal angle, the horizontal angle can be recovered from
> the sensor dimensions and focal length:
>
> ```
> horizontal FOV = 2 · atan( sensor_width / (2 · focal_length) )
> ```

### 4.3 Video & Detection

| Parameter | Value |
|---|---|
| Video compression | H.265 / H.264 |
| Frame rate | up to 30 fps |
| Detection range (person, reliable) | up to 15 m |
| Night vision | IR LEDs, effective range up to 30 m |
| Motion detection | on-device, pixel-based |

### 4.4 Network & Power

| Parameter | Value |
|---|---|
| Ethernet | 10/100 Mbps, auto-MDIX |
| Power | PoE IEEE 802.3at, 48 V ⎓ 0.35 A |
| Protocols | ONVIF, RTSP, HTTPS, MQTT |

## 5. Mounting

Mount the camera so the lens axis is level. For perimeter use, aim the
lens so the property line crosses the **middle third** of the frame.
Avoid pointing the lens directly at the sun; glare will wash out the
image during the hours around noon.

## 6. Troubleshooting

| Symptom | Likely cause |
|---|---|
| Status LED stays red | No PoE power — check the injector and cable |
| Image is dark at night | IR cut filter stuck — reboot the camera |
| Horizontal lines in the image | Lens fogged after rain — wipe the lens dry |

---

*VigilantCam GmbH · Sample document for open-source testing. Not affiliated with any real product.*
