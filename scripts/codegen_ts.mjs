// EMEngine TypeScript codegen (execution-plan task 1R-06, contract decision CD-039).
//
// Step 2 of the one schema pipeline:
//   1. python -m emengine.schema.export   -> python/emengine/schema/generated/json/*.schema.json
//   2. node scripts/codegen_ts.mjs        -> python/emengine/schema/generated/typescript/*.ts
//
// Usage: node scripts/codegen_ts.mjs [--check] [--json-dir DIR] [--out-dir DIR]
//   --check   generate in memory, compare with the output directory, list stale,
//             missing and unexpected entries on stderr and exit 1 (writes nothing).
//
// Every model is declared exactly once: definitions from all schema files are merged
// into one table (same name must mean the same schema), each definition is owned by
// one output module, and references to other definitions become imported type names.

import fs from 'node:fs';
import path from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';

import { compile } from 'json-schema-to-typescript';

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const DEFAULT_JSON_DIR = path.join(REPO_ROOT, 'python', 'emengine', 'schema', 'generated', 'json');
const DEFAULT_OUT_DIR = path.join(REPO_ROOT, 'python', 'emengine', 'schema', 'generated', 'typescript');

const SCHEMA_SUFFIX = '.schema.json';
const REF_PREFIX = '#/$defs/';
const VERSION_KEY = 'x-emengine-schema-version';
const WIRE_FILE = 'wire';
const ERRORS_FILE = 'errors';

// Schema file (without suffix) -> owning TypeScript module, in ownership priority order.
// A definition that occurs in several files is declared by the first one listed here.
const FILE_OWNERS = [
  ['errors', 'errors'],
  ['manifest', 'models'],
  ['parameters', 'models'],
  ['geometry', 'models'],
  ['stackup', 'models'],
  ['materials', 'models'],
  ['setup', 'models'],
  ['solver', 'models'],
  ['post', 'models'],
  ['package_manifest', 'models'],
  ['metadata', 'models'],
  ['runspec', 'run_contract'],
  ['event', 'run_contract'],
  ['wire', 'wire'],
];
const MODEL_MODULES = ['errors', 'models', 'run_contract', 'wire'];
const METHODS_MODULE = 'methods';
const INDEX_MODULE = 'index';

// Keywords whose value is a map of name -> schema, one schema, or a list of schemas.
const SCHEMA_MAP_KEYWORDS = new Set(['properties', 'patternProperties', 'dependentSchemas']);
const SCHEMA_KEYWORDS = new Set(['items', 'additionalProperties', 'propertyNames', 'contains', 'not']);
const SCHEMA_LIST_KEYWORDS = new Set(['anyOf', 'oneOf', 'allOf']);
// Annotation or validation-only keywords with no TypeScript meaning.
const DROPPED_KEYWORDS = new Set(['title', 'default', 'discriminator', 'if', 'then', 'else', '$comment']);
// An allOf member built only from these keywords refines values and adds no shape.
const REFINEMENT_ONLY_KEYWORDS = new Set(['properties', 'required', 'if', 'then', 'else', 'propertyNames']);

class CodegenError extends Error {}

function compareStrings(a, b) {
  return a < b ? -1 : a > b ? 1 : 0;
}

function sortedKeys(object) {
  return Object.keys(object).sort(compareStrings);
}

function isPlainObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

/** Canonical JSON text of a schema with the pydantic `title` annotations removed. */
function comparableForm(schema) {
  const strip = (value, insideMap) => {
    if (Array.isArray(value)) {
      return value.map((item) => strip(item, false));
    }
    if (!isPlainObject(value)) {
      return value;
    }
    const out = {};
    for (const key of sortedKeys(value)) {
      if (!insideMap && key === 'title') {
        continue;
      }
      out[key] = strip(value[key], !insideMap && (SCHEMA_MAP_KEYWORDS.has(key) || key === '$defs'));
    }
    return out;
  };
  return JSON.stringify(strip(schema, false));
}

function parseArgs(argv) {
  const options = { check: false, jsonDir: DEFAULT_JSON_DIR, outDir: DEFAULT_OUT_DIR };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--check') {
      options.check = true;
    } else if (arg === '--json-dir' || arg === '--out-dir') {
      const value = argv[i + 1];
      if (value === undefined || value.startsWith('--')) {
        throw new CodegenError(`${arg} requires a directory argument`);
      }
      options[arg === '--json-dir' ? 'jsonDir' : 'outDir'] = path.resolve(value);
      i += 1;
    } else {
      throw new CodegenError(`unknown argument: ${arg}`);
    }
  }
  return options;
}

function readSchemaFiles(jsonDir) {
  if (!fs.existsSync(jsonDir)) {
    throw new CodegenError(`schema directory not found: ${jsonDir}`);
  }
  const known = new Map(FILE_OWNERS);
  const found = new Map();
  for (const entry of fs.readdirSync(jsonDir).sort(compareStrings)) {
    if (!entry.endsWith(SCHEMA_SUFFIX)) {
      throw new CodegenError(`unexpected entry in schema directory: ${entry}`);
    }
    const stem = entry.slice(0, -SCHEMA_SUFFIX.length);
    if (!known.has(stem)) {
      throw new CodegenError(`schema file has no owner module: ${entry}`);
    }
    found.set(stem, JSON.parse(fs.readFileSync(path.join(jsonDir, entry), 'utf8')));
  }
  for (const [stem] of FILE_OWNERS) {
    if (!found.has(stem)) {
      throw new CodegenError(`schema file is missing: ${stem}${SCHEMA_SUFFIX}`);
    }
  }
  return found;
}

function schemaVersion(files) {
  const versions = new Set();
  for (const [stem] of FILE_OWNERS) {
    const version = files.get(stem)[VERSION_KEY];
    if (typeof version !== 'string') {
      throw new CodegenError(`${stem}${SCHEMA_SUFFIX} has no ${VERSION_KEY}`);
    }
    versions.add(version);
  }
  if (versions.size !== 1) {
    throw new CodegenError(`schema files disagree on ${VERSION_KEY}: ${[...versions].sort(compareStrings).join(', ')}`);
  }
  return [...versions][0];
}

/** Merge every `$defs` entry and every root schema into one name -> definition table. */
function collectDefinitions(files) {
  const table = new Map();
  const add = (name, schema, stem, module) => {
    if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(name)) {
      throw new CodegenError(`definition name is not a TypeScript identifier: ${name} (${stem})`);
    }
    const form = comparableForm(schema);
    const prior = table.get(name);
    if (prior === undefined) {
      table.set(name, { name, schema, form, stem, module });
    } else if (prior.form !== form) {
      throw new CodegenError(
        `definition ${name} differs between ${prior.stem}${SCHEMA_SUFFIX} and ${stem}${SCHEMA_SUFFIX}`,
      );
    }
  };
  for (const [stem, module] of FILE_OWNERS) {
    const document = files.get(stem);
    const defs = document.$defs ?? {};
    for (const name of sortedKeys(defs)) {
      add(name, defs[name], stem, module);
    }
    if (stem === WIRE_FILE) {
      continue; // wire.schema.json is a definition bundle without a root type
    }
    if (typeof document.title !== 'string') {
      throw new CodegenError(`${stem}${SCHEMA_SUFFIX} has no root title`);
    }
    const root = {};
    for (const key of sortedKeys(document)) {
      const rootOnly = key === '$schema' || key === '$defs' || key === '$comment' || key === 'title';
      if (!rootOnly && !key.startsWith('x-emengine-')) {
        root[key] = document[key];
      }
    }
    add(document.title, root, stem, module);
  }
  return table;
}

/**
 * Rewrite one draft 2020-12 definition into the form json-schema-to-typescript reads:
 * references become `tsType` names, tuples use draft-07 `items` arrays, annotation
 * and validation-only keywords are dropped. Referenced names are added to `refs`.
 */
function toCompilerSchema(schema, table, refs) {
  if (typeof schema === 'boolean') {
    return schema;
  }
  if (!isPlainObject(schema)) {
    throw new CodegenError(`schema node is not an object: ${JSON.stringify(schema)}`);
  }
  if (typeof schema.$ref === 'string') {
    if (!schema.$ref.startsWith(REF_PREFIX)) {
      throw new CodegenError(`unsupported $ref: ${schema.$ref}`);
    }
    const target = schema.$ref.slice(REF_PREFIX.length);
    if (!table.has(target)) {
      throw new CodegenError(`unresolved $ref: ${schema.$ref}`);
    }
    refs.add(target);
    const out = { tsType: target };
    if (typeof schema.description === 'string') {
      out.description = schema.description;
    }
    return out;
  }
  const recurse = (node) => toCompilerSchema(node, table, refs);
  const out = {};
  for (const key of sortedKeys(schema)) {
    const value = schema[key];
    if (DROPPED_KEYWORDS.has(key) || key === 'prefixItems') {
      continue;
    }
    if (key === 'items' && Array.isArray(schema.prefixItems)) {
      continue; // handled with prefixItems below
    }
    if (SCHEMA_MAP_KEYWORDS.has(key)) {
      out[key] = Object.fromEntries(sortedKeys(value).map((name) => [name, recurse(value[name])]));
    } else if (SCHEMA_KEYWORDS.has(key)) {
      out[key] = recurse(value);
    } else if (key === 'allOf') {
      const shaped = value.filter(
        (member) => !isPlainObject(member) || !Object.keys(member).every((k) => REFINEMENT_ONLY_KEYWORDS.has(k)),
      );
      if (shaped.length > 0) {
        out[key] = shaped.map(recurse);
      }
    } else if (SCHEMA_LIST_KEYWORDS.has(key)) {
      out[key] = value.map(recurse);
    } else {
      out[key] = value;
    }
  }
  if (Array.isArray(schema.prefixItems)) {
    out.items = schema.prefixItems.map(recurse);
    if (schema.items === false) {
      out.additionalItems = false;
    } else if (schema.items !== undefined) {
      out.additionalItems = recurse(schema.items);
    } else if (schema.maxItems !== schema.prefixItems.length) {
      throw new CodegenError('open tuple (prefixItems without items:false or matching maxItems) is not supported');
    }
  }
  return out;
}

function stripCommentsAndStrings(text) {
  return text.replace(/\/\*[\s\S]*?\*\/|\/\/[^\n]*|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'/g, '');
}

function normalizeText(text) {
  const lines = text.replace(/\r\n?/g, '\n').split('\n').map((line) => line.replace(/[ \t]+$/, ''));
  return `${lines.join('\n').replace(/\n+$/, '')}\n`;
}

async function compileDefinition(entry, table) {
  const refs = new Set();
  const schema = toCompilerSchema(entry.schema, table, refs);
  const text = await compile(schema, entry.name, {
    bannerComment: '',
    declareExternallyReferenced: false,
    unknownAny: true,
    format: true,
    style: { printWidth: 100, singleQuote: false, endOfLine: 'lf' },
  });
  const declared = [...text.matchAll(/^export (?:interface|type|enum|const) (\w+)/gm)].map((match) => match[1]);
  if (declared.length !== 1 || declared[0] !== entry.name) {
    throw new CodegenError(
      `definition ${entry.name} compiled to [${declared.join(', ')}] instead of exactly one declaration`,
    );
  }
  refs.delete(entry.name);
  return { name: entry.name, module: entry.module, refs, text: normalizeText(text).trimEnd() };
}

function importLines(module, names, table) {
  const byModule = new Map();
  for (const name of [...names].sort(compareStrings)) {
    const owner = table.get(name)?.module;
    if (owner === undefined) {
      throw new CodegenError(`${module}.ts references unknown type ${name}`);
    }
    if (owner !== module) {
      byModule.set(owner, [...(byModule.get(owner) ?? []), name]);
    }
  }
  return [...byModule.keys()].sort(compareStrings).map((owner) => {
    const list = byModule.get(owner).map((name) => `  ${name},`).join('\n');
    return `import type {\n${list}\n} from "./${owner}";`;
  });
}

function banner(version) {
  return [
    '/* eslint-disable */',
    '/**',
    ' * GENERATED FILE - DO NOT EDIT.',
    ` * Source: python/emengine/schema/generated/json/*.schema.json (schema version ${version})`,
    ' * Regenerate with: python -m emengine.schema.export && node scripts/codegen_ts.mjs',
    ' */',
  ].join('\n');
}

function assembleFile(version, imports, blocks) {
  const sections = [banner(version)];
  if (imports.length > 0) {
    sections.push(imports.join('\n'));
  }
  sections.push(...blocks);
  return normalizeText(sections.join('\n\n'));
}

function readAnnotation(document, key, file) {
  const value = document[key];
  if (!isPlainObject(value) || Object.keys(value).length === 0) {
    throw new CodegenError(`${file}${SCHEMA_SUFFIX} has no ${key} annotation`);
  }
  return value;
}

/** `export const NAME = { A: -1, ... } as const;` ordered from -32001 downwards. */
function codeConstant(constName, codes) {
  const names = Object.keys(codes);
  for (const name of names) {
    if (!/^[A-Z][A-Z0-9_]*$/.test(name) || !Number.isInteger(codes[name])) {
      throw new CodegenError(`invalid error-code entry ${name}: ${JSON.stringify(codes[name])}`);
    }
  }
  names.sort((a, b) => codes[b] - codes[a] || compareStrings(a, b));
  const lines = names.map((name) => `  ${name}: ${codes[name]},`);
  return `export const ${constName} = {\n${lines.join('\n')}\n} as const;`;
}

/**
 * `export const NAME = <JSON> as const;` for every entry of the constants
 * annotation. Keys are quoted, so the text is plain JSON and valid TypeScript.
 */
function constantBlocks(constants) {
  return sortedKeys(constants).map((name) => {
    if (!/^[A-Z][A-Z0-9_]*$/.test(name)) {
      throw new CodegenError(`invalid constant name ${JSON.stringify(name)}`);
    }
    return `export const ${name} = ${JSON.stringify(constants[name], null, 2)} as const;`;
  });
}

/**
 * Named aliases for unions and enums that the JSON Schemas define inline (so
 * json-schema-to-typescript gives them no name). Each alias is an indexed
 * access into a generated interface: it cannot drift from the field it names,
 * and tsc fails if the field is removed. Order: [alias, owner type, field, element?].
 */
const NAMED_ALIASES = [
  ['ArtifactKind', 'ArtifactEvent', 'artifact_kind', false],
  ['DomainProfile', 'ProjectManifest', 'domain_profile', false],
  ['FaceMap', 'GeometryBuildResult', 'face_map', false],
  ['GeometryNode', 'GeometryDAG', 'nodes', true],
  ['RunnerName', 'RunSpec', 'runner', false],
  ['SlicePlane', 'ResultsLoadParams', 'plane', false],
  ['SolverEngine', 'SolverConfig', 'engine', false],
];

function aliasBlock(use) {
  const lines = NAMED_ALIASES.map(([alias, owner, field, element]) => {
    const access = `NonNullable<${use(owner, `alias ${alias}`)}[${JSON.stringify(field)}]>`;
    return `export type ${alias} = ${access}${element ? '[number]' : ''};`;
  });
  return [
    '/** Names for unions and enums the schemas define inline (indexed access, never retyped). */',
    'export type ModuleName = keyof ModulePayloadByName;',
    ...lines,
  ].join('\n');
}

function typeName(value, table, context) {
  if (typeof value !== 'string' || !table.has(value)) {
    throw new CodegenError(`${context} names unknown type ${JSON.stringify(value)}`);
  }
  return value;
}

function methodsModule(version, wire, table) {
  const methods = readAnnotation(wire, 'x-emengine-methods', WIRE_FILE);
  const notifications = readAnnotation(wire, 'x-emengine-notifications', WIRE_FILE);
  const payloads = readAnnotation(wire, 'x-emengine-results-payloads', WIRE_FILE);
  const modules = readAnnotation(wire, 'x-emengine-modules', WIRE_FILE);
  const constants = readAnnotation(wire, 'x-emengine-constants', WIRE_FILE);
  const used = new Set();
  const use = (value, context) => {
    const name = typeName(value, table, context);
    used.add(name);
    return name;
  };
  const methodNames = sortedKeys(methods);
  const notificationNames = sortedKeys(notifications);
  const queryNames = sortedKeys(payloads);
  const nameList = (names) => names.map((name) => `  ${JSON.stringify(name)},`).join('\n');
  const methodLines = methodNames.map((name) => {
    const params = use(methods[name].params, `method ${name} params`);
    const result = use(methods[name].result, `method ${name} result`);
    return `  ${JSON.stringify(name)}: { params: ${params}; result: ${result} };`;
  });
  const notificationLines = notificationNames.map((name) => {
    const params = use(notifications[name].params, `notification ${name} params`);
    return `  ${JSON.stringify(name)}: { params: ${params} };`;
  });
  const payloadLines = queryNames.map(
    (query) => `  ${JSON.stringify(query)}: ${use(payloads[query], `results payload ${query}`)};`,
  );
  const moduleNames = sortedKeys(modules);
  const moduleTypeLines = moduleNames.map(
    (name) => `  ${JSON.stringify(name)}: ${use(modules[name].type, `module ${name} type`)};`,
  );
  const moduleFileLines = moduleNames.map((name) => {
    if (typeof modules[name].file !== 'string' || modules[name].file === '') {
      throw new CodegenError(`module ${name} has no file path`);
    }
    return `  ${JSON.stringify(name)}: ${JSON.stringify(modules[name].file)},`;
  });
  const blocks = [
    `/** Wire schema version these types were generated from. */\nexport const SCHEMA_VERSION = ${JSON.stringify(version)} as const;`,
    `/** JSON-RPC request methods: params and result type per method name. */\nexport interface EMEngineMethodMap {\n${methodLines.join('\n')}\n}`,
    'export type EMEngineMethodName = keyof EMEngineMethodMap;',
    `export const EMENGINE_METHOD_NAMES = [\n${nameList(methodNames)}\n] as const;`,
    `/** Server-to-client notifications: params type per notification name. */\nexport interface EMEngineNotificationMap {\n${notificationLines.join('\n')}\n}`,
    'export type EMEngineNotificationName = keyof EMEngineNotificationMap;',
    `export const EMENGINE_NOTIFICATION_NAMES = [\n${nameList(notificationNames)}\n] as const;`,
    `/** Result payload of emengine/results/load, selected by the request's query. */\nexport interface ResultsPayloadByQuery {\n${payloadLines.join('\n')}\n}`,
    'export type ResultsQueryName = keyof ResultsPayloadByQuery;',
    `/** Root type of each module file, selected by the module name of emengine/module/save. */\nexport interface ModulePayloadByName {\n${moduleTypeLines.join('\n')}\n}`,
    `/** Project-relative path of each module file. */\nexport const MODULE_FILES = {\n${moduleFileLines.join('\n')}\n} as const;`,
    aliasBlock(use),
    ...constantBlocks(constants),
  ];
  return assembleFile(version, importLines(METHODS_MODULE, used, table), blocks);
}

function assertUniqueExports(outputs) {
  const seen = new Map();
  for (const [file, text] of outputs) {
    for (const match of text.matchAll(/^export (?:interface|type|enum|const) (\w+)/gm)) {
      if (seen.has(match[1])) {
        throw new CodegenError(`${match[1]} is exported by both ${seen.get(match[1])} and ${file}`);
      }
      seen.set(match[1], file);
    }
  }
}

async function generate(jsonDir) {
  const files = readSchemaFiles(jsonDir);
  const version = schemaVersion(files);
  const table = collectDefinitions(files);

  const compiled = [];
  for (const name of [...table.keys()].sort(compareStrings)) {
    compiled.push(await compileDefinition(table.get(name), table));
  }

  const extraBlocks = {
    errors: [
      codeConstant('ERROR_CODES', readAnnotation(files.get(ERRORS_FILE), 'x-emengine-error-codes', ERRORS_FILE)),
      'export type ErrorCodeName = keyof typeof ERROR_CODES;',
    ],
    wire: [
      codeConstant(
        'PROTOCOL_ERROR_CODES',
        readAnnotation(files.get(WIRE_FILE), 'x-emengine-protocol-error-codes', WIRE_FILE),
      ),
      'export type ProtocolErrorCodeName = keyof typeof PROTOCOL_ERROR_CODES;',
    ],
  };

  const outputs = new Map();
  for (const module of MODEL_MODULES) {
    const own = compiled.filter((item) => item.module === module);
    const refs = new Set(own.flatMap((item) => [...item.refs]));
    const blocks = [...own.map((item) => item.text), ...(extraBlocks[module] ?? [])];
    outputs.set(`${module}.ts`, assembleFile(version, importLines(module, refs, table), blocks));
  }
  outputs.set(`${METHODS_MODULE}.ts`, methodsModule(version, files.get(WIRE_FILE), table));
  assertUniqueExports(outputs);

  const reexports = [...MODEL_MODULES, METHODS_MODULE].map((module) => `export * from "./${module}";`);
  outputs.set(`${INDEX_MODULE}.ts`, assembleFile(version, [], [reexports.join('\n')]));

  for (const [file, text] of outputs) {
    if (/\bany\b/.test(stripCommentsAndStrings(text))) {
      throw new CodegenError(`${file} contains the type "any"`);
    }
  }
  const ordered = [...outputs].sort(([a], [b]) => compareStrings(a, b));
  return new Map(ordered.map(([file, text]) => [file, Buffer.from(text, 'utf8')]));
}

function findProblems(outputs, outDir) {
  const problems = [];
  const existing = fs.existsSync(outDir) ? fs.readdirSync(outDir) : [];
  for (const [file, bytes] of outputs) {
    const target = path.join(outDir, file);
    if (!existing.includes(file)) {
      problems.push(`missing: ${file}`);
    } else if (!fs.statSync(target).isFile() || !fs.readFileSync(target).equals(bytes)) {
      problems.push(`stale: ${file}`);
    }
  }
  for (const entry of existing) {
    if (!outputs.has(entry)) {
      problems.push(`unexpected: ${entry}`);
    }
  }
  return problems.sort(compareStrings);
}

function writeOutputs(outputs, outDir) {
  fs.mkdirSync(outDir, { recursive: true });
  for (const [file, bytes] of outputs) {
    const target = path.join(outDir, file);
    const temp = path.join(outDir, `.${file}.${process.pid}.tmp`);
    try {
      fs.writeFileSync(temp, bytes);
      fs.renameSync(temp, target);
    } finally {
      fs.rmSync(temp, { force: true });
    }
    console.log(target);
  }
}

async function main(argv) {
  const options = parseArgs(argv);
  const outputs = await generate(options.jsonDir);
  if (options.check) {
    const problems = findProblems(outputs, options.outDir);
    if (problems.length > 0) {
      for (const problem of problems) {
        console.error(problem);
      }
      console.error('typescript codegen: out of date; run "node scripts/codegen_ts.mjs"');
      return 1;
    }
    console.log('typescript codegen: up to date');
    return 0;
  }
  writeOutputs(outputs, options.outDir);
  for (const problem of findProblems(outputs, options.outDir)) {
    console.error(`warning: ${problem}`);
  }
  return 0;
}

try {
  process.exitCode = await main(process.argv.slice(2));
} catch (error) {
  if (!(error instanceof CodegenError)) {
    throw error;
  }
  console.error(`codegen_ts: ${error.message}`);
  process.exitCode = 2;
}
