/** @type {import('tailwindcss').Config} */
export default {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        claude: {
          bg: '#FAF9F5',
          sidebar: '#F0EEE6',
          surface: '#FFFFFF',
          bubble: '#F0EEE6',
          border: '#E5E3DC',
          text: '#141413',
          muted: '#6B6A66',
          accent: '#D97757',
          accentHover: '#C66546',
          accentSoft: '#F7EBE6',
          darkBg: '#262624',
          darkSidebar: '#1F1F1D',
          darkSurface: '#30302E',
          darkBorder: '#3E3E3B',
          darkText: '#ECEBE6',
          darkMuted: '#9E9D96',
          darkAccentSoft: '#3D2B24',
        },
      },
      fontFamily: {
        sans: ['Inter', 'ui-sans-serif', 'system-ui', '-apple-system', 'sans-serif'],
        serif: ['Newsreader', 'Georgia', 'Cambria', 'Times New Roman', 'serif'],
      },
    },
  },
  plugins: [require('@tailwindcss/typography')],
}
