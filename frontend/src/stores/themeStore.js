import { create } from 'zustand'
import { persist } from 'zustand/middleware'

export const useThemeStore = create(
    persist(
        (set, get) => ({
            theme: 'neo-fintech',
            setTheme: (theme) => {
                set({ theme })
                // Apply theme to document root
                document.documentElement.setAttribute('data-theme', theme)
            },
            initTheme: () => {
                const theme = get().theme
                document.documentElement.setAttribute('data-theme', theme)
            }
        }),
        {
            name: 'qa_theme_storage',
        }
    )
)
