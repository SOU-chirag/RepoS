import {test} from 'node:test';
import assert from 'node:assert/strict';
import {normalizeSemantic,normalizeAgent,compareIssues} from '../src/discovery.js';
test('normalizes both engine shapes and matches issue URLs',()=>{
 const url='https://github.com/a/b/issues/1';
 const a=normalizeSemantic([{issue_url:url,issue_title:'Fix',match_score:90}]);
 const b=normalizeAgent({shortlist:[{url:url+'/',title:'Fix',match_score:70}]});
 const rows=compareIssues(a,b);assert.equal(rows.length,1);assert.equal(rows[0].semantic.score,90);assert.equal(rows[0].agent.score,70);
});
test('handles empty and disjoint results',()=>{assert.deepEqual(compareIssues([],[]),[]);assert.equal(compareIssues([{url:'a'}],[{url:'b'}]).length,2)});
test('adds investigated issue missing from shortlist',()=>{const rows=normalizeAgent({investigation:{issue:{url:'x',title:'Fix'}}});assert.equal(rows.length,1);assert.equal(rows[0].selected,true)});
