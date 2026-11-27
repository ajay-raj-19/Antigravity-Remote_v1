import { useState } from 'react';
import { CompanionProvider } from './lib/CompanionContext';
import ChatPage from './pages/ChatPage';
import SettingsPage from './pages/SettingsPage';
import { AntigravityLogo, CloseIcon } from './components/Icons';

function Shell() {
  const [settingsOpen, setSettingsOpen] = useState(false);

  return (
    <div className="app-viewport">
      <ChatPage onOpenSettings={() => setSettingsOpen(true)} />

      {settingsOpen && (
        <div className="settings-overlay" role="dialog" aria-label="Pairing & Settings">
          <header className="top-app-bar">
            <div className="top-bar-left">
              <AntigravityLogo className="w-6 h-6" />
              <h1 className="top-bar-session-title">Pairing &amp; Settings</h1>
            </div>
            <button
              type="button"
              className="icon-btn"
              aria-label="Close settings"
              onClick={() => setSettingsOpen(false)}
            >
              <CloseIcon className="w-5 h-5" />
            </button>
          </header>
          <div className="settings-scroll">
            <SettingsPage />
          </div>
        </div>
      )}
    </div>
  );
}

export default function App() {
  return (
    <CompanionProvider>
      <Shell />
    </CompanionProvider>
  );
}
