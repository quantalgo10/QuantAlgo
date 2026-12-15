import { useSessionStore } from '../stores/sessionStore'

/**
 * Hook to access current trading session info
 * Uses global Zustand store synced via Socket.IO
 */
export const useSessionInfo = () => {
  const session = useSessionStore()
  return session
}

export default useSessionInfo
