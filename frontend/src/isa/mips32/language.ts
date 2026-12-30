import type { Language } from '../types';

/** The name of a label and its colon, as the assembler reads them: letters of any alphabet, digits, _ . and $. */
const LABEL = /^\s*[A-Za-z_.$\u00c0-\uffff][\w.$\u00c0-\uffff]*\s*:/;

export const language: Language = {
  name: 'MIPS',
  id: 'mips',
  comment: '#',
  label: new RegExp(LABEL.source + '[\\s,]*'),
  tokens: {
    tokenizer: {
      root: [
        [/#.*$/, 'comment'],
        [LABEL, 'type.identifier'],
        [/^\s*(\.[a-z_]+)/, 'directive'],
        [/^\s*([a-z][a-z0-9.]*)/, 'keyword'],
        [/\.[a-z_]+/, 'directive'],
        [/%[A-Za-z_]\w*/, 'variable'], // a parameter of a macro
        [/\$[a-z0-9]+/, 'variable'],
        [/-?0x[0-9a-fA-F]+/, 'number'],
        [/-?\d+(\.\d+)?/, 'number'],
        [/"([^"\\]|\\.)*"/, 'string'],
        [/'([^'\\]|\\.)'/, 'string'],
        [/[(),]/, 'delimiter'],
        [/[A-Za-z_][\w.$]*/, 'identifier'],
      ],
    },
  },
};
