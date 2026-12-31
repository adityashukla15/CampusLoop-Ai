# Optional Firebase Cloud Messaging adapter

The PostgreSQL notification system and browser Web Push flow do not require
Firebase. This page applies only to the optional FCM adapter retained for
native FCM tokens and gated legacy compatibility.

Set `FCM_ENABLED=true` only when the separate worker is built with
`requirements-firebase.txt` and has authorized Firebase Admin credentials.
Keep `FCM_ENABLED=false` for the standard worker image. FCM must be enabled on
the API before it accepts FCM device tokens; the worker also needs a database
URL and the shared `DEVICE_SUBSCRIPTION_ENCRYPTION_KEY` (or the legacy
`FCM_DEVICE_TOKEN_ENCRYPTION_KEY` during key continuity).

Do not put Firebase Admin credentials in frontend settings. The frontend no
longer uses the Firebase Web SDK for browser notification registration. Use
the standard Web Push API and `VITE_WEB_PUSH_PUBLIC_KEY` for browser push.

Provider responses are recorded as delivery attempts. A successful provider
acceptance is not confirmation of delivery to a device, and a database failure
after provider acceptance can result in a duplicate retry. This is
at-least-once behavior, not exactly-once delivery.

See [NOTIFICATIONS.md](./NOTIFICATIONS.md) for the provider-independent
architecture, worker deployment, configuration variables, and verification
limits.
