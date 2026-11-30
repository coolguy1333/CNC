export default {
  extends: ['@commitlint/config-conventional'],
  rules: {
    'type-enum': [2, 'always', ['feat', 'fix', 'docs', 'chore', 'refactor', 'test', 'ci', 'perf', 'build', 'revert']],
    // Commit bodies may carry long links (e.g. session URLs).
    'body-max-line-length': [0],
    'footer-max-line-length': [0],
  },
};
