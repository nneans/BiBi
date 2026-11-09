import {
  createContext,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";

type ThemeMode = "light" | "dark" | "auto";
type ResolvedTheme = "light" | "dark";

type ThemeContextType = {
  /** the theme in effect */
  theme: ResolvedTheme;
  /** the chosen setting ("auto" follows the system) */
  themeMode: ThemeMode;
  setThemeMode: (mode: ThemeMode) => void;
  toggleTheme: () => void;
};

const ThemeContext = createContext<ThemeContextType | undefined>(undefined);

// Storage can be blocked (private window, site data off): the theme is then just not remembered.
function readStored(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function writeStored(key: string, value: string) {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // not remembered
  }
}

const isMode = (v: string | null): v is ThemeMode =>
  v === "light" || v === "dark" || v === "auto";

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [themeMode, setThemeMode] = useState<ThemeMode>("light");
  const [theme, setTheme] = useState<ResolvedTheme>("light");
  const [isInitialized, setIsInitialized] = useState(false);

  useEffect(() => {
    const saved = readStored("theme-mode");
    setThemeMode(isMode(saved) ? saved : "light");
    setIsInitialized(true);
  }, []);

  useEffect(() => {
    if (!isInitialized) return;
    writeStored("theme-mode", themeMode);
    if (themeMode !== "auto") {
      setTheme(themeMode);
      return;
    }
    const mediaQuery = window.matchMedia("(prefers-color-scheme: dark)");
    const handleChange = () => setTheme(mediaQuery.matches ? "dark" : "light");
    handleChange();
    mediaQuery.addEventListener("change", handleChange);
    return () => mediaQuery.removeEventListener("change", handleChange);
  }, [themeMode, isInitialized]);

  useEffect(() => {
    if (!isInitialized) return;
    const root = document.documentElement;
    root.classList.toggle("dark", theme === "dark");
    root.setAttribute("data-color-scheme", theme);
  }, [theme, isInitialized]);

  const toggleTheme = () => setThemeMode(theme === "light" ? "dark" : "light");

  return (
    <ThemeContext.Provider
      value={{ theme, themeMode, setThemeMode, toggleTheme }}
    >
      {children}
    </ThemeContext.Provider>
  );
}

export const useTheme = () => {
  const context = useContext(ThemeContext);
  if (context === undefined) {
    throw new Error("useTheme must be used within a ThemeProvider");
  }
  return context;
};
