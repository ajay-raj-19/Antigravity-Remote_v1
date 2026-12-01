const DB_NAME = 'antigravity-remote';
const STORE_NAME = 'device-auth';
const RECORD_KEY = 'current';

export interface StoredDeviceAuth {
  deviceId: string;
  deviceToken: string;
  companionUrl: string;
  publicKeySpkiB64: string;
  privateKey: CryptoKey;
  lastSeq: number;
}

function b64urlEncode(bytes: Uint8Array): string {
  let binary = '';
  for (let i = 0; i < bytes.length; i++) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, '');
}

export function canonicalJson(value: unknown): string {
  if (value === null || typeof value !== 'object') {
    return JSON.stringify(value);
  }
  if (Array.isArray(value)) {
    return '[' + value.map((item) => (item === undefined ? 'null' : canonicalJson(item))).join(',') + ']';
  }
  const obj = value as Record<string, unknown>;
  const keys = Object.keys(obj)
    .filter((k) => obj[k] !== undefined)
    .sort();
  return (
    '{' +
    keys.map((k) => `${JSON.stringify(k)}:${canonicalJson(obj[k])}`).join(',') +
    '}'
  );
}

let cachedDbPromise: Promise<IDBDatabase> | null = null;

function openAuthDb(): Promise<IDBDatabase> {
  if (!cachedDbPromise) {
    cachedDbPromise = new Promise<IDBDatabase>((resolve, reject) => {
      const req = indexedDB.open(DB_NAME, 1);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains(STORE_NAME)) {
          db.createObjectStore(STORE_NAME);
        }
      };
      req.onsuccess = () => {
        const db = req.result;
        db.onclose = () => {
          cachedDbPromise = null;
        };
        db.onversionchange = () => {
          db.close();
          cachedDbPromise = null;
        };
        resolve(db);
      };
      req.onerror = () => {
        cachedDbPromise = null;
        reject(req.error);
      };
    });
  }
  return cachedDbPromise;
}

export async function loadDeviceAuth(): Promise<StoredDeviceAuth | null> {
  const db = await openAuthDb();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_NAME, 'readonly');
    const store = tx.objectStore(STORE_NAME);
    const req = store.get(RECORD_KEY);
    req.onsuccess = () => resolve((req.result as StoredDeviceAuth | undefined) ?? null);
    req.onerror = () => reject(req.error);
  });
}

export async function saveDeviceAuth(auth: StoredDeviceAuth): Promise<void> {
  const db = await openAuthDb();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_NAME, 'readwrite');
    tx.objectStore(STORE_NAME).put(auth, RECORD_KEY);
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
}

export async function clearDeviceAuth(): Promise<void> {
  const db = await openAuthDb();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_NAME, 'readwrite');
    tx.objectStore(STORE_NAME).delete(RECORD_KEY);
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
}

export async function generateDeviceKeypair(): Promise<{
  privateKey: CryptoKey;
  publicKeySpkiB64: string;
}> {
  if (!window.crypto?.subtle) {
    throw new Error(
      'WebCrypto (crypto.subtle) requires HTTPS or localhost. Open the PWA over HTTPS.'
    );
  }
  const keyPair = await crypto.subtle.generateKey(
    { name: 'ECDSA', namedCurve: 'P-256' },
    false,
    ['sign', 'verify']
  );
  const spki = await crypto.subtle.exportKey('spki', keyPair.publicKey);
  return {
    privateKey: keyPair.privateKey,
    publicKeySpkiB64: b64urlEncode(new Uint8Array(spki)),
  };
}

export async function signOutboundEnvelope(
  privateKey: CryptoKey,
  envelope: {
    type: string;
    seq: number;
    timestamp: string;
    device_id: string;
    payload: Record<string, unknown>;
  }
): Promise<string> {
  const signingText = `${envelope.type}|${envelope.seq}|${envelope.timestamp}|${envelope.device_id}|${canonicalJson(
    envelope.payload
  )}`;
  const data = new TextEncoder().encode(signingText);
  const sigBuf = await crypto.subtle.sign(
    { name: 'ECDSA', hash: 'SHA-256' },
    privateKey,
    data
  );
  return b64urlEncode(new Uint8Array(sigBuf));
}
