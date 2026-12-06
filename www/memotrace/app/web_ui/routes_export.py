#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MemoTrace 留痕 Web 服务 — 导出路由
HTML(ZIP) / CSV / TXT / DOCX / JSON / 联系人 / 全部CSV / 批量导出
"""
import os
import shutil
import traceback
import zipfile
import io
import csv
import json
from urllib.parse import quote

from flask import Blueprint, jsonify, request, send_file

from app.web_ui.config import MEMOTRACE_DIR, EXPORT_DIR
from app.web_ui.helpers import build_msg_types, get_contact_or_default, regenerate_contact_resources, MESSAGE_TYPES_CONFIG
from app.DataBase import msg_db, micro_msg_db
from app.DataBase.hard_link import decodeExtraBuf

os.makedirs(EXPORT_DIR, exist_ok=True)

export_bp = Blueprint('export', __name__)


# =========================== 媒体包 (ZIP) ===========================

MEDIA_SUB_DIRS = ['image', 'voice', 'video', 'emoji', 'file', 'music', 'avatar']


@export_bp.route('/export/media_zip/<wxid>')
def export_media_zip(wxid):
    """将某联系人的媒体资源（图片/语音/视频/表情/文件）打包为 zip 直接下载。
    每次调用都会实时重新生成，确保拿到的是最新媒体。"""
    if not msg_db.open_flag:
        return jsonify({'error': '数据库未连接'}), 503
    try:
        contact_obj = get_contact_or_default(wxid)
        enabled = request.args.get('types',
            'image,voice,video,emoji,file,music,share_card').split(',')
        msg_types = build_msg_types(enabled)
        msg_types[1] = True

        export_dir = regenerate_contact_resources(contact_obj, msg_types)

        zip_base = os.path.join(MEMOTRACE_DIR, 'data', '聊天记录', f'{contact_obj.remark}_媒体包')
        zip_file = f'{zip_base}.zip'
        # 先删除上一次生成的媒体包，避免残留旧包
        if os.path.exists(zip_file):
            os.remove(zip_file)

        with zipfile.ZipFile(zip_file, 'w', zipfile.ZIP_DEFLATED) as zf:
            for sub in MEDIA_SUB_DIRS:
                subdir = os.path.join(export_dir, sub)
                if not os.path.isdir(subdir):
                    continue
                for root, _, files in os.walk(subdir):
                    for fn in files:
                        fp = os.path.join(root, fn)
                        zf.write(fp, os.path.relpath(fp, export_dir))

        if os.path.exists(zip_file):
            return send_file(zip_file, as_attachment=True,
                             download_name=f'{_safe_export_name(contact_obj.remark)}_媒体包.zip',
                             mimetype='application/zip')
        return jsonify({'error': '媒体生成失败'}), 500
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# =========================== 一键打包 (全部资源 ZIP) ===========================

@export_bp.route('/export/package/<wxid>')
def export_package(wxid):
    """将某联系人的文字记录 + 媒体资源一并打包为 zip 直接下载。
    打包前自动删除上一次生成的压缩包，避免残留旧包/混淆。"""
    if not msg_db.open_flag:
        return jsonify({'error': '数据库未连接'}), 503
    try:
        contact_obj = get_contact_or_default(wxid)
        enabled = request.args.get('types',
            'text,image,voice,video,emoji,system,refer_msg,file,music,share_card,transfer,call').split(',')
        msg_types = build_msg_types(enabled)
        msg_types[1] = True

        # 实时重新生成媒体资源，保留聊天窗口 HTML（一并打包进 zip）
        export_dir = regenerate_contact_resources(contact_obj, msg_types, keep_html=True)

        # 同时生成文字记录到导出目录，一并打包
        from app.util.exporter.exporter_csv import CSVExporter
        from app.util.exporter.exporter_txt import TxtExporter
        from app.util.exporter.exporter_docx import DocxExporter
        from app.util.exporter.exporter_json import JsonExporter
        from app.util.exporter.exporter_md import MarkdownExporter
        CSVExporter(contact_obj, type_=0, time_range=None).to_csv()
        TxtExporter(contact_obj, type_=5, message_types=msg_types, time_range=None).export()
        DocxExporter(contact_obj, type_=1, message_types=msg_types, time_range=None).export()
        JsonExporter(contact_obj, type_=6, message_types={}, time_range=None).to_json()
        MarkdownExporter(contact_obj, type_=5, message_types=msg_types, time_range=None).export()

        zip_base = os.path.join(MEMOTRACE_DIR, 'data', '聊天记录', f'{contact_obj.remark}_打包')
        zip_file = f'{zip_base}.zip'
        # 打包前自动删除上一次压缩包
        if os.path.exists(zip_file):
            os.remove(zip_file)

        shutil.make_archive(zip_base, 'zip',
                            root_dir=os.path.dirname(export_dir),
                            base_dir=os.path.basename(export_dir))

        if os.path.exists(zip_file):
            return send_file(zip_file, as_attachment=True,
                             download_name=f'{_safe_export_name(contact_obj.remark)}_打包.zip',
                             mimetype='application/zip')
        return jsonify({'error': '打包失败'}), 500
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# =========================== CSV ===========================

@export_bp.route('/export/csv/<wxid>')
def export_csv(wxid):
    if not msg_db.open_flag:
        return jsonify({'error': '数据库未连接'}), 503
    try:
        contact_obj = get_contact_or_default(wxid)
        from app.util.exporter.exporter_csv import CSVExporter
        exporter = CSVExporter(contact_obj, type_=0, message_types={}, time_range=None)
        exporter.to_csv()

        filename = os.path.join(_export_folder(contact_obj, 'csv'), f'{contact_obj.remark}_utf8.csv')
        if os.path.exists(filename):
            return send_file(filename, as_attachment=True, download_name=f'{_safe_export_name(contact_obj.remark)}_聊天记录.csv')
        return jsonify({'error': '导出文件未生成'}), 500
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# =========================== TXT ===========================

@export_bp.route('/export/txt/<wxid>')
def export_txt(wxid):
    if not msg_db.open_flag:
        return jsonify({'error': '数据库未连接'}), 503
    try:
        contact_obj = get_contact_or_default(wxid)
        enabled = request.args.get('types', 'text,image,voice,video,emoji,system,refer_msg,file,music,share_card').split(',')
        msg_types = build_msg_types(enabled)
        msg_types[1] = True

        from app.util.exporter.exporter_txt import TxtExporter
        exporter = TxtExporter(contact_obj, type_=5, message_types=msg_types, time_range=None)
        exporter.export()

        filename = os.path.join(_export_folder(contact_obj, 'txt'), f'{contact_obj.remark}.txt')
        if os.path.exists(filename):
            return send_file(filename, as_attachment=True, download_name=f'{_safe_export_name(contact_obj.remark)}_聊天记录.txt')
        return jsonify({'error': '导出文件未生成'}), 500
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# =========================== DOCX ===========================

@export_bp.route('/export/docx/<wxid>')
def export_docx(wxid):
    if not msg_db.open_flag:
        return jsonify({'error': '数据库未连接'}), 503
    try:
        contact_obj = get_contact_or_default(wxid)
        enabled = request.args.get('types', 'text,image,voice,emoji,system,refer_msg,file,share_card').split(',')
        msg_types = build_msg_types(enabled)
        msg_types[1] = True

        from app.util.exporter.exporter_docx import DocxExporter
        exporter = DocxExporter(contact_obj, type_=1, message_types=msg_types, time_range=None)
        exporter.export()

        filename = os.path.join(_export_folder(contact_obj, 'docx'), f'{contact_obj.remark}.docx')
        if os.path.exists(filename):
            return send_file(filename, as_attachment=True,
                download_name=f'{_safe_export_name(contact_obj.remark)}_聊天记录.docx',
                mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
        return jsonify({'error': '导出文件未生成'}), 500
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# =========================== JSON 训练数据 ===========================

@export_bp.route('/export/json/<wxid>')
def export_json(wxid):
    if not msg_db.open_flag:
        return jsonify({'error': '数据库未连接'}), 503
    try:
        contact_obj = get_contact_or_default(wxid)
        from app.util.exporter.exporter_json import JsonExporter
        exporter = JsonExporter(contact_obj, type_=6, message_types={}, time_range=None)
        exporter.to_json()

        train_file = os.path.join(MEMOTRACE_DIR, 'data', '聊天记录', f"{contact_obj.remark}({contact_obj.wxid})", f'{contact_obj.remark}_train.json')
        dev_file = os.path.join(MEMOTRACE_DIR, 'data', '聊天记录', f"{contact_obj.remark}({contact_obj.wxid})", f'{contact_obj.remark}_dev.json')

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
            if os.path.exists(train_file):
                zf.write(train_file, f'{contact_obj.remark}_train.json')
            if os.path.exists(dev_file):
                zf.write(dev_file, f'{contact_obj.remark}_dev.json')
        buf.seek(0)
        return send_file(buf, as_attachment=True, download_name=f'{_safe_export_name(contact_obj.remark)}_JSON训练数据.zip',
            mimetype='application/zip')
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# =========================== Markdown ===========================

@export_bp.route('/export/md/<wxid>')
def export_markdown(wxid):
    if not msg_db.open_flag:
        return jsonify({'error': '数据库未连接'}), 503
    try:
        contact_obj = get_contact_or_default(wxid)
        enabled = request.args.get('types', 'text,image,voice,video,emoji,system,refer_msg,file,share_card').split(',')
        msg_types = build_msg_types(enabled)
        msg_types[1] = True

        from app.util.exporter.exporter_md import MarkdownExporter
        exporter = MarkdownExporter(contact_obj, type_=5, message_types=msg_types, time_range=None)
        exporter.export()

        filename = os.path.join(MEMOTRACE_DIR, 'data', '聊天记录', f"{contact_obj.remark}({contact_obj.wxid})", f'{contact_obj.remark}.md')
        if os.path.exists(filename):
            return send_file(filename, as_attachment=True,
                             download_name=f'{_safe_export_name(contact_obj.remark)}_聊天记录.md',
                             mimetype='text/markdown')
        return jsonify({'error': '导出文件未生成'}), 500
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# =========================== HTML (内嵌媒体网页) ===========================

def export_contact_html(contact_obj, msg_types, time_range=None):
    """生成某联系人的内嵌媒体 HTML 聊天记录，返回生成的 html 文件路径（不删除）。"""
    from app.util.exporter.exporter_html import HtmlExporter

    exporter = HtmlExporter(contact_obj, type_=2, message_types=msg_types, time_range=time_range)
    exporter.export()

    html_file = os.path.join(MEMOTRACE_DIR, 'data', '聊天记录', f"{contact_obj.remark}({contact_obj.wxid})", 'index.html')
    return html_file


@export_bp.route('/export/html/<wxid>')
def export_html(wxid):
    if not msg_db.open_flag:
        return jsonify({'error': '数据库未连接'}), 503
    try:
        contact_obj = get_contact_or_default(wxid)
        enabled = request.args.get('types', ','.join(MESSAGE_TYPES_CONFIG.keys())).split(',')
        msg_types = build_msg_types(enabled)
        msg_types[1] = True

        html_file = export_contact_html(contact_obj, msg_types)
        folder = os.path.join(MEMOTRACE_DIR, 'data', '聊天记录', f"{contact_obj.remark}({contact_obj.wxid})")
        if os.path.isdir(folder):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
                for root, _, files in os.walk(folder):
                    for f in files:
                        fp = os.path.join(root, f)
                        zf.write(fp, os.path.relpath(fp, folder))
            buf.seek(0)
            return send_file(buf, as_attachment=True,
                             download_name=f'{_safe_export_name(contact_obj.remark)}_聊天记录.zip',
                             mimetype='application/zip')
        return jsonify({'error': 'HTML 生成失败'}), 500
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# =========================== 联系人 CSV ===========================

@export_bp.route('/export/contacts')
def export_contacts_csv():
    try:
        filename = os.path.join(EXPORT_DIR, 'contacts.csv')
        columns = ['UserName', 'Alias', 'Type', 'Remark', 'NickName',
                   'gender', 'telephone', 'signature', 'country', 'province', 'city']

        contacts = []
        if micro_msg_db.open_flag:
            contacts = micro_msg_db.get_contact()
        else:
            try:
                top = msg_db.get_chatted_top_contacts(top_n=9999999, contain_chatroom=True)
                contacts = [[wxid, '', 0, wxid, wxid, '', '', '', '', None] for wxid, _ in top]
            except Exception:
                pass

        with open(filename, mode='w', newline='', encoding='utf-8-sig') as f:
            writer = csv.writer(f)
            writer.writerow(columns)
            for contact in contacts:
                detail = decodeExtraBuf(contact[9]) if len(contact) > 9 and contact[9] else {}
                gender_code = detail.get('gender', 0)
                gender = {0: '未知', 1: '男', 2: '女'}.get(gender_code, '未知')
                region = detail.get('region') or ('', '', '')
                writer.writerow([*contact[:5], gender,
                    detail.get('telephone',''), detail.get('signature',''),
                    region[0] if len(region) > 0 else '',
                    region[1] if len(region) > 1 else '',
                    region[2] if len(region) > 2 else ''])
        return send_file(filename, as_attachment=True, download_name='微信联系人.csv')
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# =========================== 全部聊天记录 CSV ===========================

@export_bp.route('/export/all_csv')
def export_all_csv():
    if not msg_db.open_flag:
        return jsonify({'error': '数据库未连接'}), 503
    try:
        from app.DataBase.package_msg import PackageMsg
        filename = os.path.join(EXPORT_DIR, 'messages_all.csv')
        columns = ['localId', 'TalkerId', 'Type', 'SubType',
                   'IsSender', 'CreateTime', 'Status', 'StrContent',
                   'StrTime', 'Remark', 'NickName', 'Sender']
        packagemsg = PackageMsg()
        messages = packagemsg.get_package_message_all()
        with open(filename, mode='w', newline='', encoding='utf-8-sig') as f:
            writer = csv.writer(f)
            writer.writerow(columns)
            writer.writerows(messages)
        return send_file(filename, as_attachment=True, download_name='全部聊天记录.csv')
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# =========================== 批量导出 ===========================

def _safe_export_name(name, fallback='联系人'):
    """净化导出文件名，防止 '/'、'..' 等造成目录穿越或覆盖已有文件。"""
    import re
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', str(name or '')).strip(' .')
    return (s or fallback)[:80]


def _export_folder(contact_obj, fmt):
    """按导出器实际落盘规则返回目录。

    CSV/TXT/DOCX 直接写 `<remark>/`；HTML/MD/JSON/打包写 `<remark>(wxid)/`。
    历史路由一律按后者拼接，导致文字格式导出后提示“文件未生成”。
    """
    base = os.path.join(MEMOTRACE_DIR, 'data', '聊天记录')
    if fmt in ('csv', 'txt', 'docx'):
        return os.path.join(base, str(contact_obj.remark))
    return os.path.join(base, f"{contact_obj.remark}({contact_obj.wxid})")


def build_batch_zip(wxids, format_type, enabled, time_range=None, progress=None, out_path=None):
    """批量导出核心逻辑：返回 (zip文件路径, results)。progress(current,total,label) 可选。"""
    if not msg_db.open_flag:
        raise RuntimeError('数据库未连接')
    supported = {'html', 'csv', 'txt', 'docx', 'json', 'md', 'package'}
    if format_type not in supported:
        raise ValueError(f'不支持的导出格式: {format_type}')
    if not wxids:
        top_contacts = msg_db.get_chatted_top_contacts(top_n=10, contain_chatroom=False)
        wxids = [c[0] for c in top_contacts]

    buf = io.BytesIO() if out_path is None else open(out_path, 'wb')
    results = []
    total = len(wxids)
    try:
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
            for idx, wxid in enumerate(wxids):
                if progress:
                    progress(idx, total, f'正在导出 {wxid}')
            for wxid in wxids:
                try:
                    contact_obj = get_contact_or_default(wxid)
                    safe_name = _safe_export_name(contact_obj.remark, wxid)
                    folder = _export_folder(contact_obj, format_type)
                    mtypes = build_msg_types(enabled)
                    mtypes[1] = True

                    if format_type == 'html':
                        export_contact_html(contact_obj, mtypes, time_range=time_range)
                        if not os.path.isdir(folder):
                            raise Exception('HTML 生成失败')
                        for root, _, files in os.walk(folder):
                            for fn in files:
                                fp = os.path.join(root, fn)
                                arc = os.path.join(safe_name, os.path.relpath(fp, folder)).replace('\\', '/')
                                zf.write(fp, arc)
                    elif format_type == 'package':
                        export_dir = regenerate_contact_resources(contact_obj, mtypes, keep_html=True)
                        from app.util.exporter.exporter_csv import CSVExporter
                        from app.util.exporter.exporter_txt import TxtExporter
                        from app.util.exporter.exporter_docx import DocxExporter
                        from app.util.exporter.exporter_json import JsonExporter
                        from app.util.exporter.exporter_md import MarkdownExporter
                        CSVExporter(contact_obj, type_=0, time_range=time_range).to_csv()
                        TxtExporter(contact_obj, type_=5, message_types=mtypes, time_range=time_range).export()
                        DocxExporter(contact_obj, type_=1, message_types=mtypes, time_range=time_range).export()
                        JsonExporter(contact_obj, type_=6, message_types={}, time_range=time_range).to_json()
                        MarkdownExporter(contact_obj, type_=5, message_types=mtypes, time_range=time_range).export()
                        for root, _, files in os.walk(export_dir):
                            for fn in files:
                                fp = os.path.join(root, fn)
                                arc = os.path.join(safe_name, os.path.relpath(fp, export_dir)).replace('\\', '/')
                                zf.write(fp, arc)
                    else:
                        if format_type == 'csv':
                            from app.util.exporter.exporter_csv import CSVExporter
                            CSVExporter(contact_obj, type_=0, message_types={}, time_range=time_range).to_csv()
                        elif format_type == 'txt':
                            from app.util.exporter.exporter_txt import TxtExporter
                            TxtExporter(contact_obj, type_=5, message_types=mtypes, time_range=time_range).export()
                        elif format_type == 'docx':
                            from app.util.exporter.exporter_docx import DocxExporter
                            DocxExporter(contact_obj, type_=1, message_types=mtypes, time_range=time_range).export()
                        elif format_type == 'json':
                            from app.util.exporter.exporter_json import JsonExporter
                            JsonExporter(contact_obj, type_=6, message_types={}, time_range=time_range).to_json()
                        elif format_type == 'md':
                            from app.util.exporter.exporter_md import MarkdownExporter
                            MarkdownExporter(contact_obj, type_=5, message_types=mtypes, time_range=time_range).export()

                        found = False
                        if format_type == 'json':
                            for s in ('_train.json', '_dev.json'):
                                fp = os.path.join(folder, f'{contact_obj.remark}{s}')
                                if os.path.exists(fp):
                                    zf.write(fp, f'{safe_name}{s}')
                                    found = True
                        else:
                            file_names = {
                                'csv': f'{contact_obj.remark}_utf8.csv',
                                'txt': f'{contact_obj.remark}.txt',
                                'docx': f'{contact_obj.remark}.docx',
                                'md': f'{contact_obj.remark}.md',
                            }
                            fp = os.path.join(folder, file_names[format_type])
                            if os.path.exists(fp):
                                zf.write(fp, f'{safe_name}{os.path.splitext(fp)[1]}')
                                found = True
                        if not found:
                            raise Exception('导出文件未生成')

                    results.append({'wxid': wxid, 'name': contact_obj.remark, 'status': 'ok'})
                except Exception as e2:
                    traceback.print_exc()
                    results.append({'wxid': wxid, 'name': wxid, 'status': 'error', 'error': str(e2)})

        if progress:
            progress(total, total, '正在打包')
        return (out_path or buf), results
    finally:
        if out_path and not buf.closed:
            buf.close()


@export_bp.route('/export/batch', methods=['POST'])
def export_batch():
    if not msg_db.open_flag:
        return jsonify({'error': '数据库未连接'}), 503
    try:
        data = request.json or {}
        wxids = data.get('wxids', [])
        format_type = data.get('format', 'csv')
        enabled = data.get('types', ['text','image','voice','video','emoji','system','refer_msg',
                                      'file','music','share_card','transfer','call'])
        # 增量导出：start/end 时间范围
        start = (data.get('start') or '').strip()
        end = (data.get('end') or '').strip()
        time_range = (start, end) if (start or end) else None
        buf, results = build_batch_zip(wxids, format_type, enabled, time_range=time_range)
        buf.seek(0)
        summary = {'ok': sum(1 for r in results if r['status'] == 'ok'),
                   'fail': sum(1 for r in results if r['status'] == 'error'),
                   'total': len(results)}
        resp = send_file(buf, as_attachment=True,
                         download_name=f'聊天记录批量导出_{format_type}.zip',
                         mimetype='application/zip')
        resp.headers['X-Export-Summary'] = quote(json.dumps(summary, ensure_ascii=False))
        return resp
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500
