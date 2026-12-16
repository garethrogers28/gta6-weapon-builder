import { createRoot } from 'react-dom/client';
import './styles/global.css';

function App() {
  return (
    <main>
      <h1>GTA 6 Weapon Builder</h1>
    </main>
  );
}

createRoot(document.getElementById('root')).render(<App />);
