# Wishlist

## Relay control

- [ ] Let users change each relay's startup behavior through an optional Home Assistant
  configuration select. Save the choice on the device so it applies at boot even when Home
  Assistant is offline. If no choice is saved, keep the channel's configured `restore_mode`.
  Reboot buttons should remain independent of this setting.

  Offer four choices so the fallback is explicit when the previous relay state is unavailable.

  | Home Assistant option | Startup behavior | Equivalent mode |
  | --- | --- | --- |
  | Restore, fallback OFF | Restore the saved state or start OFF if unavailable | `RESTORE_DEFAULT_OFF` |
  | Restore, fallback ON | Restore the saved state or start ON if unavailable | `RESTORE_DEFAULT_ON` |
  | Always OFF | Start OFF on every boot | `ALWAYS_OFF` |
  | Always ON | Start ON on every boot | `ALWAYS_ON` |

- [ ] Evaluate an opt-in button to restart equipment downstream of the EARU breaker.
  Check how to verify contact state. A trip, maintenance request or explicit OFF during the delay
  must cancel the restart. Use the existing protected relay command and recheck all interlocks
  before restoring power. Test on hardware before deployment.
