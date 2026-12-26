// Copy this file to private_config.h and fill the local values.
// private_config.h is excluded by the repository .gitignore.

const char WIFI_SSID[] = "";
const char WIFI_PASSWORD[] = "";
const char DEVICE_ID[] = "";
const char DEVICE_WRITE_TOKEN[] = "";

// Public trust certificate, not a secret. Keep this empty until the correct
// PEM root CA for the Worker HTTPS certificate is identified.
const char TLS_ROOT_CA[] = R"PEM(
-----BEGIN CERTIFICATE-----
Paste the full content of the downloaded file.
-----END CERTIFICATE-----
)PEM";  // PEM root CA for HTTPS certificate validation.
