// Where the Flask API lives
const DEPLOY_URL = "http://YOUR_DNS_NAME";

// When you open the pages on your own computer, use your local Flask instead.
const API_BASE =
  location.protocol === "file:" ||
  location.hostname === "127.0.0.1" ||
  location.hostname === "localhost"
    ? "http://127.0.0.1:5000"
    : DEPLOY_URL;