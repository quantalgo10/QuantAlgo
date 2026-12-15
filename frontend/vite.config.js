import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'path'

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [react()],
  resolve: {
    // Single React instance for the whole app (app code + every dependency).
    dedupe: ['react', 'react-dom'],
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    port: 5173,
    host: true,
    // Allow Cloudflare Tunnel hostnames (Vite blocks unknown Host with 403)
    allowedHosts: [
      'quantalgo.rudrapriyam.in',
      '.rudrapriyam.in',
      'localhost',
    ],
    // Fix HMR WebSocket connection issues
    hmr: {
      host: 'localhost',
      port: 5173,
      protocol: 'ws'
    },
    proxy: {
      // Proxy API requests to FastAPI backend
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true
      },
      // Proxy WebSocket connections
      '/ws': {
        target: 'ws://localhost:8000',
        ws: true
      },
      '/socket.io': {
        target: 'http://localhost:8000',
        ws: true
      }
    }
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
    // 🚀 OPTIMIZATION: Reduce chunk size warnings
    chunkSizeWarningLimit: 2000,
    // 🚀 OPTIMIZATION: Minification
    minify: 'terser',
    terserOptions: {
      compress: {
        drop_console: true,  // Remove console.log in production
        drop_debugger: true
      }
    },
    rollupOptions: {
      output: {
        // 🚀 OPTIMIZATION: Code splitting with manual chunks
        manualChunks: (id) => {
          if (id.includes('node_modules')) {
            // 🔧 FIX: Bundle ALL dependencies into a single vendor chunk
            // This eliminates circular dependency issues and "Cannot access before initialization"
            // errors caused by aggressive code splitting of interconnected libraries (like Recharts/React).
            return 'vendor';
          }
        },
        // 🚀 OPTIMIZATION: Better chunk naming
        chunkFileNames: 'assets/[name]-[hash].js',
        entryFileNames: 'assets/[name]-[hash].js',
        assetFileNames: 'assets/[name]-[hash].[ext]'
      }
    }
  },
  // 🚀 OPTIMIZATION: Pre-bundle dependencies
  // Every package that imports React must be pre-bundled up-front, otherwise Vite
  // discovers it at runtime and re-optimizes it in a second pass. That produces two
  // React copies ("Cannot read properties of null (reading 'useContext')").
  optimizeDeps: {
    include: [
      'react',
      'react/jsx-runtime',
      'react-dom',
      'react-dom/client',
      'react-router-dom',
      'react-router',
      'lucide-react',
      'react-hot-toast',
      'react-grid-layout',
      'react-window',
      'recharts',
      'zustand',
      'socket.io-client',
      'lightweight-charts',
      'axios',
      'clsx',
      'date-fns',
      'lodash',
      'tailwind-merge'
    ]
  }
})
