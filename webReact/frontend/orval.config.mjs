/** @type {import('orval').defineConfig} */
export default {
  seafiles: {
    input: {
      target: '../openapi.json',
    },
    output: {
      mode: 'split',
      target: 'src/generated/seafilesApi.ts',
      schemas: 'src/generated/model',
      client: 'fetch',
      override: {
        mutator: {
          path: 'src/api/mutator.ts',
          name: 'customFetch',
        },
      },
    },
  },
};
