/** @type {import('next').NextConfig} */
const config = {
  // Keep the demo route bundles resident while switching between pages.
  // This is a dev compiler cache. It does not cache page data or disable HMR.
  onDemandEntries: { maxInactiveAge: 30 * 60 * 1000, pagesBufferLength: 24 }
}
export default config
