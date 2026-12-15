import { Link, useLocation } from 'react-router-dom'
import { ChevronRight, Home } from 'lucide-react'

/**
 * 🍞 Breadcrumb Navigation Component
 * 
 * Automatically generates breadcrumbs based on current route.
 * Shows: Home > Current Page
 */

// Route name mappings
const ROUTE_NAMES = {
  '/': 'Home',
  '/welcome': 'Welcome',
  '/dashboard': 'Dashboard',
  '/strategy': 'Strategy',
  '/signals': 'Signals',
  '/option-chain': 'Option Chain',
  '/live-trade': 'Live Trade',
  '/paper-trade': 'Paper Trade',
  '/performance': 'Performance',
  '/system-health': 'System Health',
  '/settings': 'Settings',
  '/admin': 'Admin',
}

const Breadcrumbs = ({ className = '' }) => {
  const location = useLocation()
  const pathname = location.pathname

  // Don't show on welcome/login pages
  if (['/welcome', '/login', '/signup', '/forgot-password'].includes(pathname)) {
    return null
  }

  // Get current page name
  const currentPageName = ROUTE_NAMES[pathname] || pathname.split('/').pop()?.replace(/-/g, ' ') || 'Page'

  return (
    <nav 
      aria-label="Breadcrumb" 
      className={`flex items-center text-sm text-dark-muted ${className}`}
    >
      <ol className="flex items-center space-x-1">
        {/* Home */}
        <li>
          <Link 
            to="/dashboard" 
            className="flex items-center hover:text-white transition-colors"
            aria-label="Go to Dashboard"
          >
            <Home className="w-4 h-4" />
          </Link>
        </li>

        {/* Separator */}
        <li aria-hidden="true">
          <ChevronRight className="w-4 h-4 text-dark-muted/50" />
        </li>

        {/* Current Page */}
        <li>
          <span 
            className="font-medium text-white capitalize"
            aria-current="page"
          >
            {currentPageName}
          </span>
        </li>
      </ol>
    </nav>
  )
}

export default Breadcrumbs
