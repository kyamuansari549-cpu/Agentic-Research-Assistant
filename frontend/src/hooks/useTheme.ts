import { useEffect, useState } from "react";

export function useTheme() {
  const [theme, setTheme] = useState(() => localStorage.getItem("ra-theme") || "dark");
  useEffect(() => {
    const root = document.documentElement;
    root.dataset.theme = theme;
    localStorage.setItem("ra-theme", theme);
    root.classList.add("theming");
    const timer = setTimeout(() => root.classList.remove("theming"), 340);
    return () => clearTimeout(timer);
  }, [theme]);
  return { isLight: theme === "light", toggleTheme: () => setTheme(t => t === "dark" ? "light" : "dark") };
}
