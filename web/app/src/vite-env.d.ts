/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_ELLA_API_MODE?: 'mock' | 'real';
  readonly VITE_ELLA_API_URL?: string;
}
interface ImportMeta {
  readonly env: ImportMetaEnv;
}
