const n = (name: string, dflt: number) => Number(process.env[name] ?? dflt);

/** Local ports for the four servers. Override with the environment if one is taken. */
export const PORTS = {
  api: n('ELLA_E2E_API_PORT', 8110),
  /** A second API whose warehouse file is writable, with the warning acknowledged. */
  apiWritable: n('ELLA_E2E_API_WRITABLE_PORT', 8111),
  web: n('ELLA_E2E_WEB_PORT', 5174),
  webWritable: n('ELLA_E2E_WEB_WRITABLE_PORT', 5175),
};
