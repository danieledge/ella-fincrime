import js from '@eslint/js';
import globals from 'globals';
import tseslint from 'typescript-eslint';
import reactHooks from 'eslint-plugin-react-hooks';
import jsxA11y from 'eslint-plugin-jsx-a11y';

export default tseslint.config(
  { ignores: ['**/dist/**', '**/node_modules/**', 'test-results/**', 'playwright-report/**', 'shots/**'] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  jsxA11y.flatConfigs.recommended,
  {
    files: ['**/*.{ts,tsx}'],
    languageOptions: { globals: { ...globals.browser, ...globals.node } },
    plugins: { 'react-hooks': reactHooks },
    rules: {
      ...reactHooks.configs.recommended.rules,
      '@typescript-eslint/no-unused-vars': ['error', { argsIgnorePattern: '^_', varsIgnorePattern: '^_' }],
      '@typescript-eslint/consistent-type-imports': 'error',
      // The product is read-only. A write verb in the API client is a bug.
      'no-restricted-syntax': [
        'error',
        {
          selector: "Property[key.name='method'][value.value=/^(PUT|PATCH|DELETE)$/]",
          message: 'ELLA is read-only toward sources. Only GET and POST (own run endpoints) are allowed.',
        },
      ],
      // Licence traps from docs/ui-ux.md section 3.5.
      'no-restricted-imports': [
        'error',
        { patterns: ['ag-grid-enterprise', 'highcharts', 'highcharts/*', 'tldraw', 'elkjs', '@blocknote/xl-*'] },
      ],
    },
  },
);
