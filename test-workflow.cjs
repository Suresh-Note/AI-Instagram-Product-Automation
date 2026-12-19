// Run with node --test test-workflow.cjs. No network, credentials or n8n server needed.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const workflow = require('./Daily Instagram Product Post.json');
const nodes = Object.fromEntries(workflow.nodes.map(n => [n.name, n]));
const schedule = workflow.nodes.find(n=>n.type==='n8n-nodes-base.scheduleTrigger').name;
const preview = 'Preview without posting';
const product = id => ({id, enabled: true, name: 'Filter', description: 'Replaceable', appearance: 'White cartridge'});
const today = '2026-12-20';

// Execute the workflow's own Code nodes against small n8n input fixtures.
function fixture(mode = 'production', executed = [schedule]) {
  const state = {};
  const data = {
    [schedule]: {timestamp: today + 'T' + String(nodes[schedule].parameters.rule.interval[0].triggerAtHour).padStart(2,'0') + ':' +
        String(nodes[schedule].parameters.rule.interval[0].triggerAtMinute).padStart(2,'0') + ':00+05:30'},
    'Account settings': {cloudinaryCloudName: 'demo'},
    'Create Instagram container': {id: '123'},
    'Verify caption and tags': {caption: 'Filter #water #home #filter'},
  };
  const $ = name => {
    assert.ok(nodes[name], 'Missing node ' + name);
    return {isExecuted: executed.includes(name), first: () => ({json: data[name]})};
  };
  const run = (name, input, index = 0) => {
    const items = [input].flat().map(json => ({json}));
    const fn = new Function('$', '$input', '$now', '$getWorkflowStaticData', '$execution', '$runIndex', nodes[name].parameters.jsCode);
    const result = fn($, {first: () => items[0], all: () => items},
      {setZone: () => ({toISODate: () => today})}, () => state, {mode}, index);
    data[name] = result[0]?.json;
    return data[name];
  };
  const branch = (name, json) => {
    const condition = nodes[name].parameters.conditions.conditions[0];
    const value = condition.leftValue;
    assert.equal(condition.operator.operation, 'true');
    const yes = typeof value === 'boolean' ? value :
      new Function('$', '$json', '$execution', 'return (' + value.slice(3,-2) + ')')($, json, {mode});
    return workflow.connections[name].main[yes ? 0 : 1][0].node;
  };
  return {state, run, branch, data, $};
}

test('Instagram receipt ends the workflow and the two preview paths cannot send a post', () => {
  assert.doesNotMatch(JSON.stringify(workflow), /WhatsApp|WAHA|127\.0\.0\.1:3011/i);
  for (const name of ['Save publication receipt','Review image and caption','Review sample and prompt'])
    assert.ok(!workflow.connections[name]);
  const {run, branch} = fixture('test', [preview,'Sample products']);
  const sample = run('Sample products', {});
  const selected = run('Choose one product',sample);
  assert.equal(branch('Sample run?',selected),'Review sample and prompt');
  assert.equal(run('Review sample and prompt',selected).product.id,sample.id);
});

test('scheduled run handles processing, publishes once and advances only after a receipt', () => {
  const {run, branch, state} = fixture();
  const rows = [product('A'),product('B')];
  const selected = run('Choose one product',rows);
  assert.equal(branch('Sample run?',selected),'Account settings');
  run('Verify caption and tags',{choices:[{message:{content:'Try it #water #filter #home'}}]});
  const post = run('Prepare Instagram post',{secure_url:'https://res.cloudinary.com/demo/image/upload/preview.jpg', format:'jpg'});
  assert.equal(branch('Scheduled execution?',post),'Create Instagram container');
  const media = nodes['Create Instagram container'].parameters;
  assert.match(media.url, /\/media$/);
  assert.deepEqual(media.bodyParameters.parameters.map(p=>p.name), ['image_url','caption']);
  assert.equal(branch('Ready to publish?',run('Check processing status',{status_code:'IN_PROGRESS'})),'Wait for processing');
  const ready = run('Check processing status',{status_code:'FINISHED'},1);
  assert.equal(branch('Ready to publish?',ready),'Publish to Instagram');
  const send = nodes['Publish to Instagram'].parameters;
  assert.match(send.url, /\/media_publish$/);
  assert.deepEqual(send.bodyParameters.parameters,[{name:'creation_id',value:'={{ $json.creationId }}'}]);
  assert.equal(ready.creationId,'123');
  assert.equal(state.lastPost,undefined);
  const receipt = run('Save publication receipt',{id:'456'});
  assert.equal(receipt.imageUrl,post.imageUrl);
  assert.equal(receipt.caption,post.caption);
  assert.equal(receipt.mediaId,'456');
  assert.equal(run('Choose one product',rows),undefined);
  state.lastPost.date='2026-12-19';
  assert.equal(run('Choose one product',rows).product.id,'B');
});

test('one configurable daily schedule in India time with a single publish path', () => {
  assert.equal(workflow.settings.timezone, 'Asia/Kolkata');
  const rules = nodes[schedule].parameters.rule.interval;
  assert.equal(rules.filter(rule=>rule.field==='days').length,1);
  assert.equal(rules[0].daysInterval,1);
  assert.ok(rules[0].triggerAtHour >= 0 && rules[0].triggerAtHour < 24);
  assert.ok(rules[0].triggerAtMinute >= 0 && rules[0].triggerAtMinute < 60);
  const follow = name => workflow.connections[name].main[0][0].node;
  assert.equal(follow(schedule), 'Read Products');
  assert.equal(follow('Publish to Instagram'), 'Save publication receipt');
  assert.equal(nodes['Publish to Instagram'].retryOnFail, false);
  assert.ok(!workflow.connections['Review image and caption']);
});

test('manual previews cannot publish, including CLI production mode', () => {
  for (const [mode, triggers, allow] of [
    ['test', [preview], false], ['test', [schedule], false],
    ['production', [preview], false], ['production', [], false],
    ['production', [schedule, preview], false], ['production', [schedule], true],
  ]) {
    const {run, branch} = fixture(mode, triggers);
    run('Choose one product', product('A'));
    const post = run('Prepare Instagram post', {secure_url:'https://res.cloudinary.com/demo/image/upload/p.jpg', format:'jpg'});
    assert.equal(post.publish, allow);
    assert.equal(branch('Scheduled execution?', post), allow ? 'Create Instagram container' : 'Review image and caption');
  }
});

test('skip disabled products, rotate and wrap only on a confirmed post, block same-day repeats', () => {
  const {run,state} = fixture();
  const rows = [product('A'), {...product('B'),enabled:false}, product('C')];
  assert.equal(run('Choose one product', rows).product.id, 'A');
  state.lastPost = {productId:'A', date:'2026-12-19'};
  assert.equal(run('Choose one product', rows).product.id, 'C');
  run('Prepare Instagram post', {secure_url:'https://res.cloudinary.com/demo/image/upload/p.jpg',format:'jpg'});
  assert.throws(() => run('Save publication receipt', {}), /Missing media ID/);
  assert.equal(state.lastPost.productId,'A');
  run('Save publication receipt', {id:'321'});
  assert.deepEqual(state.lastPost,{date:today,productId:'C',mediaId:'321'});
  assert.equal(run('Choose one product', rows),undefined);
  state.lastPost.date = '2026-12-19';
  assert.equal(run('Choose one product', rows).product.id,'A');
});

test('reject invalid product rows, duplicate hashtags and exhausted publishing quotas', () => {
  const {run} = fixture();
  assert.throws(() => run('Choose one product', []), /Enable/);
  assert.throws(() => run('Choose one product', [product('A'),product('A')]), /Duplicate/);
  assert.throws(() => run('Choose one product', {...product('A'),name:''}), /Missing/);
  assert.throws(() => run('Verify caption and tags', {choices:[{message:{content:'Test #a #A #b'}}]}), /hashtags/);
  assert.throws(() => run('Check publishing quota', {data:[{quota_usage:10,config:{quota_total:10}}]}), /quota reached/);
});

test('wait for Instagram, stop on errors and only publish a finished container', () => {
  const {run,branch} = fixture();
  const status = (status_code, index) => run('Check processing status',{status_code},index);
  assert.equal(branch('Ready to publish?',status('IN_PROGRESS',3)), 'Wait for processing');
  for (const code of ['ERROR','EXPIRED','PUBLISHED','IN_PROGRESS']) {
    assert.throws(() => status(code,4), /not ready/);
  }
  const ready = status('FINISHED',4);
  assert.equal(ready.creationId,'123');
  assert.equal(branch('Ready to publish?',ready),'Publish to Instagram');
});
