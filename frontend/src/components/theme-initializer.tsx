"use client";

import { useLayoutEffect } from "react";

export function ThemeInitializer() {
  useLayoutEffect(() => {
    document.documentElement.classList.toggle("dark", window.localStorage.getItem("zuxoia.theme") === "dark");
  }, []);
  return null;
}
