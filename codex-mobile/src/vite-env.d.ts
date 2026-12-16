/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_MOBILE_GATEWAY_URL?: string
  readonly VITE_MOBILE_LOCAL_BRIDGE?: string
  readonly VITE_DISABLE_LOCAL_BRIDGE?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
