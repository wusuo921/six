import streamlit as st
import subprocess
import json
import os
import time

st.set_page_config(page_title="智能体恢复准入演示", page_icon="🛡️", layout="wide")

st.title("🛡️ 智能体检查点恢复准入系统")
st.markdown("这是一个**真实可用**的演示界面。系统会调用底层恢复程序进行真实的完整性校验与语义核验。")

# 分两列展示
col1, col2 = st.columns(2)

with col1:
    st.markdown("### 📝 1. 编辑迁移契约 (migration_contract)")
    default_contract = {
        "change_type": "tool_sem_change",
        "target_tool": "search",
        "old_sem": ["query:keyword", "result:list"],
        "new_sem": ["query:keyword", "result:list"], 
        "old_idmap": {},
        "new_idmap": {},
        "recheck_results": {"planner": True, "summarizer": True, "notifier": True}
    }
    contract_text = st.text_area("修改契约 JSON：", value=json.dumps(default_contract, ensure_ascii=False, indent=2), height=300)

with col2:
    st.markdown("### 📦 2. 编辑检查点 (checkpoint)")
    default_checkpoint = {
        "schema_version": 1,
        "components": [
            {"comp_id": "planner", "snapshot_hash": "a1b2c3d4", "state": {"goal": "find course notes", "step": 2}},
            {"comp_id": "summarizer", "snapshot_hash": "e5f6g7h8", "state": {"draft": "course notes found", "step": 3}},
            {"comp_id": "notifier", "snapshot_hash": "i9j0k1l2", "state": {"pending_message": "Notes are ready"}}
        ]
    }
    checkpoint_text = st.text_area("修改检查点 JSON：", value=json.dumps(default_checkpoint, ensure_ascii=False, indent=2), height=300)

st.divider()

threshold = st.slider("设置语义重叠阈值 (Threshold)", min_value=0.0, max_value=1.0, value=0.5, step=0.1)

if st.button("🚀 发起真实恢复请求", use_container_width=True):
    try:
        # 校验 JSON 格式
        contract_data = json.loads(contract_text)
        checkpoint_data = json.loads(checkpoint_text)
        
        # 写入真实临时文件
        contract_file = "temp_contract.json"
        checkpoint_file = "temp_checkpoint.json"
        
        with open(contract_file, "w", encoding="utf-8") as f:
            json.dump(contract_data, f, ensure_ascii=False, indent=2)
        with open(checkpoint_file, "w", encoding="utf-8") as f:
            json.dump(checkpoint_data, f, ensure_ascii=False, indent=2)
            
        st.success("✅ 文件已成功写入本地。正在调用底层引擎...")
        
        # 真实调用你同学的底层代码
        command = f"python agent_restore.py restore {checkpoint_file} {contract_file} --threshold {threshold}"
        
        with st.spinner('正在执行一致性校验与语义判定...'):
            result = subprocess.run(command, shell=True, capture_output=True, text=True, errors='ignore', cwd=os.getcwd())
            output = result.stdout.strip()
            
            if not output:
                st.error("底层程序无输出，请检查控制台报错。")
                st.text(result.stderr)
            else:
                try:
                    # 提取底层吐出来的 JSON
                    start = output.find('{')
                    end = output.rfind('}') + 1
                    res_data = json.loads(output[start:end])
                    
                    recovery = res_data.get("recovery", res_data) 
                    decision = recovery.get("decision", "未知")
                    note = recovery.get("note", "")
                    
                    if not note and "errors" in res_data:
                        note = "完整性校验失败：" + str(res_data["errors"])
                    elif not note:
                        note = "（详见底层判定数据）"
                    
                    st.markdown(f"### 📊 执行结果：`{decision}`")
                    
                    # 根据底层真实反馈亮灯
                    if decision == "full_restart":
                        st.warning(f"⚠️ **准入结果：拒绝恢复旧状态（执行整体重启）** \n\n 📝 **说明：** {note}")
                    elif decision == "local_verify" and res_data.get("admitted", False):
                        st.success(f"✅ **准入结果：允许恢复（局部核验通过）** \n\n 📝 **说明：** {note}")
                    else:
                        st.error(f"❌ **准入结果：阻断恢复（隔离拦截）** \n\n 📝 **说明：** {note}")
                    
                    with st.expander("查看底层详细判定数据", expanded=True):
                        st.json(res_data)
                        
                except Exception as e:
                    st.error("解析输出失败，原始输出如下：")
                    st.text(output)
                    
    except json.JSONDecodeError:
        st.error("JSON 格式错误！请检查您输入的契约或检查点内容（注意英文双引号）。")
    except Exception as e:
        st.error(f"发生未知错误：{e}")