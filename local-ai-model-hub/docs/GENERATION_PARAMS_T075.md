# T-075 generation parameter validation

Date: 2026-08-22

`GenerationParameters` validates context length, maximum output, temperature,
top-p and up to 16 bounded stop strings. Output must be smaller than context;
invalid values fail before routing or provider execution.
