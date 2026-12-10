import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';

export type Theme = 'light' | 'dark';

interface ThemeValue {
  theme: Theme;
  toggleTheme: () => void;
}

const KEY = 'perimeter.theme';
const ThemeContext = createContext<ThemeValue>({ theme: 'light', toggleTheme: () => {} });

function stored(): Theme {
  try {
    return localStorage.getItem(KEY) === 'dark' ? 'dark' : 'light';
  } catch {
    return 'light';
  }
}

/** Light or dark for the whole app. The choice is kept in localStorage; nothing else is stored with it. */
export function ThemeProvider({ children }: Readonly<{ children: ReactNode }>) {
  const [theme, setTheme] = useState<Theme>(stored);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem(KEY, theme);
    } catch {
      // Private browsing can refuse storage; the toggle still works for this visit.
    }
  }, [theme]);

  const toggleTheme = useCallback(() => setTheme((t) => (t === 'dark' ? 'light' : 'dark')), []);
  const value = useMemo(() => ({ theme, toggleTheme }), [theme, toggleTheme]);

  return (
    <ThemeContext.Provider value={value}>
      <div className="pf" data-theme={theme}>{children}</div>
    </ThemeContext.Provider>
  );
}

export const useTheme = (): ThemeValue => useContext(ThemeContext);

/** The square half-filled toggle from the design, labelled with the current theme. */
export function ThemeToggle({ compact = false }: Readonly<{ compact?: boolean }>) {
  const { theme, toggleTheme } = useTheme();
  return (
    <button
      type="button"
      className="tgl"
      style={compact ? { height: 36 } : undefined}
      onClick={toggleTheme}
      aria-label="Toggle light and dark theme"
    >
      <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
        <rect x="1.5" y="1.5" width="13" height="13" fill="none" stroke="currentColor" strokeWidth="1.3" />
        <path d="M1.5 14.5L14.5 1.5V14.5Z" fill="currentColor" />
      </svg>
      <span>{theme === 'dark' ? 'DARK' : 'LIGHT'}</span>
    </button>
  );
}
