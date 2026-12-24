'use strict'

const { execFileSync } = require('node:child_process')
const { readFileSync, writeFileSync } = require('node:fs')
const { resolve } = require('node:path')
const { runInNewContext } = require('node:vm')

const read = file => readFileSync(resolve(__dirname, file), 'utf8')
const root = resolve(__dirname, '../..')
const { readings, studyRevision, buildSteps, coreFlows, capabilities, modules, anchors, anchorReadings,
  learningUnits, lessons, experiments } = runInNewContext([
  'art.js', 'lab.js', 'course.js', 'references.js', 'curriculum.js', 'capabilities.js', 'deep-content.js',
  'core-readings.js', 'core-surfaces.js', 'core-integrations.js', 'build-content.js', 'flow-content.js',
  'learning-plan.js', 'workshop.js',
].map(read).join('\n') + '\n;({ readings, studyRevision, buildSteps, coreFlows, capabilities, ' +
  'modules, anchors, anchorReadings, learningUnits, lessons, experiments })')
const originals = new Map()
const extracts = {}
const files = {}
const ids = new Set()
const flowTestLines = {}

function source(file) {
  if (!originals.has(file)) {
    originals.set(file, execFileSync('git', ['show', studyRevision + ':' + file], {
      cwd: root, encoding: 'utf8',
    }).split('\n'))
  }
  return originals.get(file)
}

for (const item of readings) {
  if (ids.has(item.id) || !modules.some(module => module.id === item.module)) {
    throw new Error('Invalid reading ' + item.id)
  }
  ids.add(item.id)
  const lines = source(item.file)
  if (!lines[item.line - 1]?.trim()) throw new Error('Missing anchor for ' + item.id)
  extracts[item.id] = item.blocks.map(([first, last]) => {
    if (first < item.line || last > lines.length || first > last) throw new Error('Invalid span for ' + item.id)
    const code = lines.slice(first - 1, last).flatMap((line, i) =>
      line.trim() && !/^\s*\/\/|^\s*#/.test(line) ? [[first + i, line.trimEnd()]] : [])
    if (code.length < 2 || code.length > 40) throw new Error(`Code span size at ${item.id}:${first}: ${code.length}`)
    return code
  })
}

for (const step of buildSteps) {
  if (!step.sources.every(id => ids.has(id))) throw new Error('Missing reading for ' + step.id)
  for (const file of step.files) {
    if (!/^\w+\.py$/.test(file)) throw new Error('Invalid teaching file ' + file)
    files[file] = read('rebuild/' + file).split('\n')
  }
}

// Treat a missing link as a broken lesson, including when later chapters are added.
const covered = new Set()
const flowMethods = new Map()
for (const flow of coreFlows) {
  if (flowMethods.has(flow.id) || !modules.some(module => module.id === flow.module) ||
      !buildSteps.some(step => step.id === flow.build) || flow.steps.length < 2 || !flow.branches.length) {
    throw new Error('Invalid workflow ' + flow.id)
  }
  const methods = [...flow.steps.map(([id]) => id), ...flow.branches.map(([, id]) => id)]
  for (const id of methods) {
    if (!ids.has(id)) throw new Error(`Missing reading for ${flow.id}: ${id}`)
    covered.add(id)
  }
  flowMethods.set(flow.id, new Set(methods))
  const [file, name] = flow.test
  const index = source(file).findIndex(line => line.startsWith('def ' + name + '('))
  if (index < 0) throw new Error(`Missing workflow test for ${flow.id}: ${name}`)
  flowTestLines[flow.id] = index + 1
}
for (const id of ids) {
  if (!covered.has(id)) throw new Error('No workflow covers ' + id)
}
for (const module of modules) {
  if (!coreFlows.some(flow => flow.module === module.id)) throw new Error('Missing module workflow: ' + module.id)
}
for (const key of Object.keys(anchors)) {
  if (!ids.has(anchorReadings[key])) throw new Error('Missing source breakpoint reading: ' + key)
}
for (const feature of capabilities.flatMap(group => group.rows)) {
  const [name, , key, moduleId, flowId, method] = feature
  if (!anchors[key] || !modules.some(module => module.id === moduleId) || !flowMethods.get(flowId)?.has(method)) {
    throw new Error('Unmapped capability ' + name)
  }
}

// New material belongs to a complete course rather than a disconnected catalogue.
const lessonFlows = new Set(learningUnits.map(unit => unit.id))
const concepts = learningUnits.flatMap(unit => unit.concepts || [])
if (learningUnits.length !== coreFlows.length || lessonFlows.size !== coreFlows.length ||
    !coreFlows.every(flow => lessonFlows.has(flow.id))) {
  throw new Error('The learning route must contain every core workflow exactly once')
}
if (concepts.length !== lessons.length || new Set(concepts).size !== lessons.length ||
    !lessons.every((_, index) => concepts.includes(index + 1))) {
  throw new Error('Every foundation concept must belong to exactly one course')
}
for (const unit of learningUnits) {
  const [question, options, correct, explanation] = unit.quiz || []
  if (!unit.focus || !question || !options?.[correct] || !explanation) {
    throw new Error('Missing course checkpoint: ' + unit.id)
  }
  const [demo, chosen] = unit.demo.split('/')
  const practice = experiments[demo]
  if (demo && (demo === 'rebuild' ? chosen !== unit.flow.build :
    !practice || (practice.cases ? !Object.hasOwn(practice.cases, chosen) : Boolean(chosen)))) {
    throw new Error('Invalid course experiment: ' + unit.id)
  }
}

function format(value, indent = '') {
  const flat = JSON.stringify(value)
  if (flat.length < 102 - indent.length) return flat
  const pad = indent + '  '
  if (typeof value === 'string') {
    return value.match(/[\s\S]{1,45}/gu).map(part => JSON.stringify(part)).join(' +\n' + pad)
  }
  if (Array.isArray(value)) return '[\n' + value.map(item => pad + format(item, pad)).join(',\n') + '\n' + indent + ']'
  return '{\n' + Object.entries(value).map(([key, item]) =>
    pad + JSON.stringify(key) + ': ' + format(item, pad)).join(',\n') + '\n' + indent + '}'
}

const generated = "'use strict'\n\n" +
  "// Generated by sync-readings.cjs from the pinned study source and teaching code.\n" +
  'const readingCode = ' + format(extracts) + '\n\nconst rebuildFiles = ' + format(files) +
  '\n\nconst workflowTestLines = ' + format(flowTestLines) + '\n'
const target = resolve(__dirname, 'deep-data.js')
if (process.argv.includes('--check')) {
  if (read('deep-data.js') !== generated) {
    process.stderr.write('deep-data.js is out of date. Run node docs/learn/sync-readings.cjs.\n')
    process.exitCode = 1
  }
} else {
  writeFileSync(target, generated, 'utf8')
}
