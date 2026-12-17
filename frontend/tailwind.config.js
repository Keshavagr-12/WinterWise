/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      colors: {
        navy: {
          950: "#070b14",
          900: "#0c1322",
          800: "#131e36",
          700: "#1c2b4a"
        }
      }
    }
  },
  plugins: []
};
