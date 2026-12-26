// Copy this file to private_config.h and fill the local values.
// private_config.h is excluded by the repository .gitignore.

struct WifiCredential {
  const char *ssid;
  const char *password;
};

// Add one entry per available 2.4 GHz Wi-Fi network.
// Keep real SSIDs and passwords in private_config.h only.
const WifiCredential WIFI_NETWORKS[] = {
  {"", ""},  // Network 1
  {"", ""},  // Network 2
};
const size_t WIFI_NETWORK_COUNT = sizeof(WIFI_NETWORKS) / sizeof(WIFI_NETWORKS[0]);

const char DEVICE_ID[] = "";
const char DEVICE_WRITE_TOKEN[] = "";

// Public trust certificate, not a secret. Keep this empty until the correct
// PEM root CA for the Worker HTTPS certificate is identified.
const char TLS_ROOT_CA[] = R"PEM(
-----BEGIN CERTIFICATE-----
Paste the full content of the downloaded file.
-----END CERTIFICATE-----
)PEM";  // PEM root CA for HTTPS certificate validation.
