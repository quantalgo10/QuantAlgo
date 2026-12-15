import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../../contexts/AuthContext'

const ProtectedRoute = ({ children }) => {
  const location = useLocation()
  const { isBootstrapping, isAuthenticated } = useAuth()

  if (isBootstrapping) {
    return (
      <div className="flex h-screen items-center justify-center bg-dark-bg text-dark-text">
        <div className="text-lg font-semibold">Loading workspace...</div>
      </div>
    )
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" replace state={{ from: location }} />
  }

  return children ?? <Outlet />
}

export default ProtectedRoute
