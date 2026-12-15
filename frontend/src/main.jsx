import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App.jsx'
import './index.css'
import { buildApiUrl } from './utils/env'

// ==================== QUANTALGO ERROR TRACKER ====================
// Custom Sentry-like error tracking for QuantAlgo

const reportError = async (errorData) => {
  try {
    await fetch(buildApiUrl('/api/errors/capture/frontend'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(errorData)
    });
  } catch (e) {
    // Silently fail - don't cause more errors
    console.debug('Error tracker: failed to report', e);
  }
};

// Capture unhandled errors
window.onerror = (message, source, lineno, colno, error) => {
  reportError({
    type: error?.name || 'UncaughtError',
    message: `${message}`,
    stack: error?.stack || `at ${source}:${lineno}:${colno}`,
    url: window.location.href,
    user_agent: navigator.userAgent,
    extra: {
      source,
      lineno,
      colno
    }
  });
};

// Capture unhandled promise rejections
window.onunhandledrejection = (event) => {
  reportError({
    type: 'UnhandledRejection',
    message: event.reason?.message || String(event.reason),
    stack: event.reason?.stack,
    url: window.location.href,
    user_agent: navigator.userAgent
  });
};

// Capture console.error calls
const originalConsoleError = console.error;
console.error = (...args) => {
  originalConsoleError.apply(console, args);
  
  // Don't report our own errors or React dev warnings
  const message = args.map(a => typeof a === 'object' ? JSON.stringify(a) : String(a)).join(' ');
  if (message.includes('Error tracker') || message.includes('Warning:')) {
    return;
  }
  
  reportError({
    type: 'ConsoleError',
    message: message.slice(0, 1000),
    url: window.location.href,
    user_agent: navigator.userAgent
  });
};

// Add breadcrumb for navigation
const originalPushState = history.pushState;
history.pushState = function(...args) {
  fetch(buildApiUrl('/api/errors/breadcrumb'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      message: `Navigate to ${args[2]}`,
      category: 'navigation',
      type: 'navigation'
    })
  }).catch(() => {});
  return originalPushState.apply(this, args);
};

// ==================== END ERROR TRACKER ====================

ReactDOM.createRoot(document.getElementById('root')).render(
  <App />
)
