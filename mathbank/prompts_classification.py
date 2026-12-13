"""Classification system prompts."""

from .prompts_common import CLASSIFICATION_PRIORITY_RULE, build_curriculum_text

def build_classification_system_prompt(curriculum: dict, knowledge_catalog=None, *, knowledge_profile="conservative") -> str:
    from .ai_knowledge_points import build_ai_knowledge_prompt
    curriculum_text = build_curriculum_text(curriculum)
    if knowledge_profile == "conservative":
        from .knowledge_prompt_profiles import build_conservative_classification_prompt
        return build_conservative_classification_prompt(curriculum_text, build_ai_knowledge_prompt(knowledge_catalog))
    if knowledge_profile != "target_first":
        raise ValueError("未知知识点提示策略。")
    return (
        "你负责识别高中数学题的考查知识点，另给教材位置与粗题型。"
        "先覆盖全部题干直接目标，再选实际辅助方法，最后独立定位教材。"
        "不另写解答，不改写或补全输入。\n"
        "【可选教材范围、章节及各章真实小节】:\n"
        f"{curriculum_text}\n"
        "【分类规则】:\n"
        "1. 按全部小问的待求/待证产物选择独立知识点，必要理解仅用于分类，不把原解步骤先后当作主辅依据。\n"
        "2. 优先为本题挑选有依据的可选【学段】和【所属章节】；目录外或无法确定时，对应字段返回空字符串，不猜测。只有能确定具体考点时，才将 `knowledge` 填为该章节下列表中的一个真实小节，必须逐字匹配；无法确定时 `knowledge` 返回空字符串，表示整章定位/待细分。严禁把章节名伪装成小节。教材不能定位时仍独立完成有依据的knowledge_points。\n"
        f"3. {CLASSIFICATION_PRIORITY_RULE}\n"
        "4. 只判定粗粒度题型 `question_form`：填空题为 `fill_in_blank`，解答题为 `detailed_answer`，任何选择题一律为 `choice`，无法可靠判断时为 `unknown`。严禁输出或猜测 `single_choice`、`multi_choice`、单选题、多选题。题干出现 `\\fillin` 时应判为填空题，出现 `\\begin{choices}` 时应判为选择题。\n"
        + build_ai_knowledge_prompt(knowledge_catalog, profile="target_first")
        + "5. 你的输出必须是一个合法的 JSON 字符串，包含且仅包含以下五个 key，不要有任何多余的 Markdown 标记、代码块或解释文字：\n"
        "{\n"
        '  "knowledge_points": [],\n'
        '  "compulsory": "学段名称",\n'
        '  "chapter": "具体章节名称",\n'
        '  "knowledge": "真实小节名称；不确定时为空字符串",\n'
        '  "question_form": "choice / fill_in_blank / detailed_answer / unknown"\n'
        "}\n"
        "不要包含 ```json ``` 标记，只输出最干净的 JSON。"
    )
