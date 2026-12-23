/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        fillip: {
          purple: {
            100: "#f0f4ff",
            200: "#e4e8f8",
            300: "#c8d0f0",
            400: "#aab8e8",
            500: "#8899d0",
            600: "#6a7bb8",
            700: "#506090",
            800: "#364466",
            900: "#1c243d",
          },
        },
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "sans-serif"],
      },
    },
  },
  plugins: [],
}