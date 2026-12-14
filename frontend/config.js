// Public configuration only. Never add credentials or tokens to this file.
// The Node server forwards /api/v1/ to FLOWPAY_API_URL (local default: port 8000).
// Browser-local fixtures require an explicit server opt-in; saved legacy mock preferences are ignored.
window.CASHWATER_CONFIG = {
  mode: 'live',
  apiBaseUrl: new URL('/api/v1/', window.location.origin).href,
  allowFixtureMode: false,
  locale: 'en-RW',
  timezone: 'Africa/Kigali'
};
