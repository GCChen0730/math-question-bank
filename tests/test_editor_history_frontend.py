"""Exercise the real editor revision, local draft and history handlers in Node."""

from test_image_lifecycle_frontend import EDITOR, IMPORT, SOURCES, run_js, section


HISTORY = (
    SOURCES
    + section(IMPORT, 'function findContentTikzImagePath', 'function resetTikzEditorState')
    + section(IMPORT, 'function hydrateEditorQuestionContent', 'function selectQuestion(item')
    + section(EDITOR, 'function selectDraft(draft)', 'function highlightActiveDraftCard')
    + section(EDITOR, 'let editorHistoryView =', 'window.refreshEditorFeedback =')
    + r"""
function blockEditorSessionChangeWhileSaving(){ return !!saveQuestionInFlight; }
function setEditorMetadataValue(input,value){input.value=value;}
function setQuestionDetailEditAvailability(){}
function renderEditorPaperMeta(){}
function switchQuestionEditorPanel(id){assert.equal(id,'content');}
function switchContentTab(id){assert.equal(id,'manual');}
let accept=false;
function confirm(){return accept;}
window.updateContentPreview=syncEditorImageReferences;
window.updateAnswerPreview=window.updateReviewPreview=()=>{};
window.renderReadOnlyQuestionAnswer=(preview,q)=>{preview.textContent=q.answer_markdown;};
elements.editCompulsory.onchange=elements.editChapter.onchange=()=>{};
function dom(){
    return {children:[],listeners:{},attrs:{},classList:{toggle(){},add(){},remove(){}},
        setAttribute(key,value){this.attrs[key]=value;},append(...items){this.children.push(...items);},
        hasChildNodes(){return this.children.length>0 || Boolean(this.textContent);},
        addEventListener(name,fn){this.listeners[name]=fn;},
        get childElementCount(){return this.children.length;},
        get textContent(){return this.text;},set textContent(text){this.text=text;this.children=[];}};
}
document.createElement=dom;
for(const id of ['editorRevisionTools','editorRevisionNotice','editorRevisionDraft','editorHistory',
    'editorHistoryStatus','editorHistoryList','editorHistoryMore','editorHistoryToggle']) elements[id]=dom();
function reply(request, payload, status=200){
    request.resolve({ok:status===200,status,json:async()=>payload});
}
function openCurrent(){
    EditorState.useQuestion({id:7,revision:5});
    elements.editContent.value='现题';elements.editSource.value='保留来源';elements.editRelatedQuestion.value='8';
    backupEditorState(7);
}
const record={revision:2,created_at:'2026-01-01T00:00:00Z',question:{
    id:7,revision:2,content:'旧题 '+mark(final),answer_markdown:'旧答案',review:'旧评析',
    question_type:'fill',category_compulsory:'不采用',source:'旧来源',related_question_id:'1',
    image_paths:[final,'https://example.invalid/out.png'],figure_size:'large',
    content_tikz_assets:[{id:'old',image_path:final,reference_image_path:reference,tikz_code:'code'}]
}};
"""
)


def test_history_load_preserves_metadata_requires_explicit_put_and_advances_revision():
    run_js(r"""
      openCurrent();
      const work=toggleEditorHistory();
      assert.equal(requests[0].url,'/api/questions/7/history');
      reply(requests[0],{status:'success',data:[record],has_more:true});await work;
      const details=elements.editorHistoryList.children[0];
      details.open=true;details.listeners.toggle();
      assert.ok(details.children[1].textContent.includes('旧来源'));
      const load=details.children[details.children.length-1];
      const more=elements.editorHistoryMore.onclick();
      assert.equal(requests[1].url,'/api/questions/7/history?before_revision=2');
      reply(requests[1],{status:'success',data:[{...record,revision:1}]});await more;
      assert.equal(elements.editorHistoryList.childElementCount,2);
      elements.editContent.value='人工改动';load.onclick();assert.equal(elements.editContent.value,'人工改动');
      accept=true;load.onclick();assert.equal(requests.length,2);
      assert.equal(isEditorModified(),true);assert.equal(EditorState.revision,5);
      assert.equal(elements.editContent.value,record.question.content);
      assert.equal(elements.editAnswerMarkdown.value,'旧答案');assert.equal(elements.editReview.value,'旧评析');
      assert.equal(elements.editQType.value,'single_choice');assert.equal(elements.editCompulsory.value,'高中');
      assert.equal(elements.editSource.value,'保留来源');assert.equal(elements.editRelatedQuestion.value,'8');
      assert.deepEqual(uploadedImages,[final]);assert.equal(FigureLayoutState.size,'large');
      assert.equal(TikzState.contentAssets[0].tikz_code,'code');
      const saving=saveQuestion(true);const request=requests[2];
      assert.equal(request.options.method,'PUT');assert.equal(request.options.body.get('expected_revision'),'5');
      assert.equal(request.options.body.get('content'),record.question.content);
      elements.editReview.value='保存期间的修改';
      reply(request,{status:'success',question:{id:7,revision:6}});assert.equal(await saving,true);
      assert.equal(EditorState.revision,6);assert.equal(isEditorModified(),true);
      const next=saveQuestion(true);assert.equal(requests[3].options.body.get('expected_revision'),'6');
      reply(requests[3],{status:'success',question:{id:7,revision:7}});assert.equal(await next,true);
      assert.equal(isEditorModified(),false);
    """, sources=HISTORY)


def test_stale_draft_conflict_never_rebases_or_clears_local_input():
    run_js(r"""
      openCurrent();elements.editContent.value='旧草稿';saveCurrentToDrafts();
      const draft=getLocalStorageDrafts()[0];assert.equal(draft.revision,5);
      EditorState.useQuestion({id:7,revision:10});selectDraft(draft);
      assert.equal(EditorState.revision,5);
      elements.editContent.value='继续编辑';const saving=saveQuestion(true);
      assert.equal(requests[0].options.body.get('expected_revision'),'5');
      reply(requests[0],{detail:{code:'question_revision_conflict',revision:10}},409);
      assert.equal(await saving,false);assert.equal(EditorState.revisionConflict,true);
      assert.equal(EditorState.revision,5);assert.equal(isEditorModified(),true);
      assert.equal(elements.editContent.value,'继续编辑');assert.ok(toasts.some(t=>t.includes('版本冲突')));
      assert.equal(await saveQuestion(true),false);assert.equal(requests.length,1);
      assert.deepEqual(getLocalStorageDrafts(),[draft]);saveCurrentToDrafts();
      assert.equal(getLocalStorageDrafts()[0].revision,5);
      selectDraft({...draft,revision:undefined});assert.equal(EditorState.revision,null);
      assert.equal(await saveQuestion(true),false);assert.equal(requests.length,1);
      EditorState.reset();assert.equal(EditorState.revisionConflict,false);
      const creating=saveQuestion(true);assert.equal(requests[1].options.method,'POST');
      assert.equal(requests[1].options.body.has('expected_revision'),false);
      reply(requests[1],{status:'success',question:{id:9,revision:1}});assert.equal(await creating,true);
      assert.equal(EditorState.revision,1);
    """, sources=HISTORY)


def test_history_late_response_wrong_identity_and_metadata_only_restore():
    run_js(r"""
      openCurrent();const pending=toggleEditorHistory();EditorState.useQuestion({id:8,revision:1});
      refreshEditorRevisionTools();assert.ok(requests[0].options.signal.aborted);
      reply(requests[0],{status:'success',data:[record]});await pending;
      assert.equal(elements.editorHistoryList.childElementCount,0);
      const wrong=toggleEditorHistory();reply(requests[1],{status:'success',data:[record]});await wrong;
      assert.equal(elements.editorHistoryList.childElementCount,0);assert.equal(elements.editorHistoryMore.textContent,'重试');
      closeEditorHistory();openCurrent();const view=toggleEditorHistory();
      reply(requests[2],{status:'success',data:[]});await view;
      assert.equal(elements.editorHistoryStatus.textContent,'暂无历史版本。');
      loadEditorHistoryContent(editorHistoryView,{revision:1,question:{id:7,content:'现题'}});
      assert.equal(isEditorModified(),true);assert.equal(EditorState.revision,5);
      assert.equal(requests.length,3);
    """, sources=HISTORY)
