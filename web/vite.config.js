// The dev server forwards /api to FastAPI. Set DOLPHIN_API_URL to use an API
// somewhere other than http://127.0.0.1:8000.
export default {
  server: {
    proxy: {
      '/api/': {
        target: process.env.DOLPHIN_API_URL || 'http://127.0.0.1:8000',
        rewrite: path => path.slice(4)
      }
    }
  }
}
