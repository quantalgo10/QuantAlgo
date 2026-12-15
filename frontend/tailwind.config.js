/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        // Dynamic Theme Colors
        primary: {
          DEFAULT: 'rgb(var(--color-primary) / <alpha-value>)',
          light: 'rgb(var(--color-primary) / 0.8)',
          dark: 'rgb(var(--color-primary) / 1)',
          glow: 'rgb(var(--color-primary) / 0.5)'
        },
        secondary: {
          DEFAULT: 'rgb(var(--color-secondary) / <alpha-value>)',
          light: 'rgb(var(--color-secondary) / 0.8)',
          dark: 'rgb(var(--color-secondary) / 1)',
          glow: 'rgb(var(--color-secondary) / 0.5)'
        },
        // Dark Void Theme Base
        dark: {
          bg: 'rgb(var(--color-bg) / <alpha-value>)',
          surface: 'rgb(var(--color-surface) / <alpha-value>)',
          card: 'rgb(var(--color-card) / <alpha-value>)',
          border: 'rgb(var(--color-border) / <alpha-value>)',
          text: 'rgb(var(--color-text) / <alpha-value>)',
          muted: 'rgb(var(--color-muted) / <alpha-value>)',
        },
        // Status Colors (Dynamic)
        profit: {
          DEFAULT: 'rgb(var(--color-profit) / <alpha-value>)',
          glow: 'rgb(var(--color-profit) / 0.4)'
        },
        loss: {
          DEFAULT: 'rgb(var(--color-loss) / <alpha-value>)',
          glow: 'rgb(var(--color-loss) / 0.4)'
        },
        warning: {
          DEFAULT: 'rgb(var(--color-warning) / <alpha-value>)',
          glow: 'rgb(var(--color-warning) / 0.4)'
        },
        info: {
          DEFAULT: 'rgb(var(--color-info) / <alpha-value>)',
          glow: 'rgb(var(--color-info) / 0.4)'
        },
        // Brand Colors
        'qa-gold': '#fbbf24',
      },
      boxShadow: {
        'glow-primary': '0 0 20px rgb(var(--color-primary) / 0.35)',
        'glow-secondary': '0 0 20px rgb(var(--color-secondary) / 0.35)',
        'glow-profit': '0 0 20px rgb(var(--color-profit) / 0.35)',
        'glow-loss': '0 0 20px rgb(var(--color-loss) / 0.35)',
        'glass': '0 8px 32px 0 rgba(0, 0, 0, 0.37)'
      },
      backgroundImage: {
        'gradient-radial': 'radial-gradient(var(--tw-gradient-stops))',
        'glass-gradient': 'linear-gradient(145deg, rgba(255,255,255,0.05) 0%, rgba(255,255,255,0.01) 100%)',
      },
      animation: {
        'pulse-slow': 'pulse 3s cubic-bezier(0.4, 0, 0.6, 1) infinite',
        'glow': 'glow 2s ease-in-out infinite',
        'float': 'float 6s ease-in-out infinite',
        'slide-up': 'slideUp 0.3s ease-out forwards',
      },
      keyframes: {
        glow: {
          '0%, 100%': { opacity: '1', boxShadow: '0 0 10px currentColor' },
          '50%': { opacity: '0.7', boxShadow: '0 0 20px currentColor' },
        },
        float: {
          '0%, 100%': { transform: 'translateY(0)' },
          '50%': { transform: 'translateY(-10px)' },
        },
        slideUp: {
          '0%': { opacity: '0', transform: 'translateY(10px)' },
          '100%': { opacity: '1', transform: 'translateY(0)' },
        }
      },
      fontFamily: {
        sans: ['Inter', 'sans-serif'],
        mono: ['JetBrains Mono', 'monospace'],
      }
    },
  },
  plugins: [],
}
