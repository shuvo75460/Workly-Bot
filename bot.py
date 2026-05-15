import telebot
from telebot.types import ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove
import json
import datetime
import threading
import time
import os
import uuid
import shutil
import re

# ============================================================
#  ⚙️  CONFIGURATION
# ============================================================
BOT_TOKEN   = "8755824649:AAEuGhgs7aXfaayGIvIx37i2xnd4O1DKQrA"
ADMIN_IDS   = [7258097604]
DATA_FILE   = "data.json"
BACKUP_FILE = "data_backup.json"
AUTO_SAVE_INTERVAL = 60   # seconds – periodic save even without changes

bot = telebot.TeleBot(BOT_TOKEN)

# ============================================================
#  📦  IN-MEMORY DATA STORE
# ============================================================
# {str(user_id): float}
user_balance = {}

# {str(user_id): "en"|"bn"}
user_lang = {}

# {str(user_id): {"state": str, "data": dict}}
user_state = {}

# {str(user_id): {"username": str, "joined_at": str, "name": str}}
user_profiles = {}

# {category_name: {task_name: {"instructions": str,
#                              "submission_fields": [str, ...],
#                              "reward": float,
#                              "payment_time_hours": int}}}
tasks_data = {}

# [{"submission_id": str, "user_id": int, "task_name": str,
#   "submitted_data": {field: value},
#   "submitted_at": str (iso), "reward": float,
#   "status": "pending"|"approved"|"rejected",
#   "payment_due_at": str|None, "paid": bool}]
pending_submissions = []

# Withdraw settings
withdraw_settings = {
    "Bkash":   {"min_amount": 0.50, "fee_type": "percentage", "fee_value": 0.10},
    "Nagad":   {"min_amount": 0.50, "fee_type": "percentage", "fee_value": 0.10},
    "Binance": {"min_amount": 0.20, "fee_type": "flat",       "fee_value": 0.025},
}

# [{"request_id": str, "user_id": int, "amount": float, "method": str,
#   "account": str, "request_time": str (iso),
#   "status": "pending"|"approved"|"rejected",
#   "transaction_id": str|None, "admin_reason": str|None}]
withdraw_requests = []

_save_lock = threading.Lock()

# ============================================================
#  💾  SAVE / LOAD  (safe atomic write + periodic backup)
# ============================================================
def save_data():
    with _save_lock:
        payload = {
            "user_balance":      user_balance,
            "user_lang":         user_lang,
            "user_state":        user_state,
            "user_profiles":     user_profiles,
            "tasks_data":        tasks_data,
            "pending_submissions": pending_submissions,
            "withdraw_settings": withdraw_settings,
            "withdraw_requests": withdraw_requests,
        }
        tmp = DATA_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.replace(tmp, DATA_FILE)          # atomic on POSIX
        shutil.copy2(DATA_FILE, BACKUP_FILE) # always keep a fresh backup


def load_data():
    global user_balance, user_lang, user_state, user_profiles
    global tasks_data, pending_submissions, withdraw_settings, withdraw_requests

    target = DATA_FILE
    if not os.path.exists(target):
        if os.path.exists(BACKUP_FILE):
            target = BACKUP_FILE
            print("Main data file missing – loading from backup.")
        else:
            print("No data file. Starting fresh.")
            save_data() # Ensure a data file is created even if empty
            return

    try:
        with open(target, "r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError:
        print(f"Corrupt data file: {target}. Trying backup.")
        if os.path.exists(BACKUP_FILE):
            try:
                with open(BACKUP_FILE, "r", encoding="utf-8") as bf:
                    data = json.load(bf)
                print("Loaded from backup successfully.")
            except json.JSONDecodeError:
                print("Backup also corrupt. Starting fresh.")
                data = {} # Start with empty data
        else:
            print("No usable backup. Starting fresh.")
            data = {} # Start with empty data
    except FileNotFoundError: # Should be caught by os.path.exists
        print("Data file not found after check. Starting fresh.")
        data = {}

    user_balance.update(data.get("user_balance", {}))
    user_lang.update(data.get("user_lang", {}))
    user_state.update(data.get("user_state", {}))
    user_profiles.update(data.get("user_profiles", {}))
    tasks_data.update(data.get("tasks_data", {}))
    # Preserve existing withdraw_settings if not in loaded data, otherwise update
    for k, v in data.get("withdraw_settings", {}).items():
        if k in withdraw_settings:
            withdraw_settings[k].update(v)

    pending_submissions.clear()
    pending_submissions.extend(data.get("pending_submissions", []))

    withdraw_requests.clear()
    withdraw_requests.extend(data.get("withdraw_requests", []))

    print(f"Data loaded. Users: {len(user_balance)}, Submissions: {len(pending_submissions)}, Withdrawals: {len(withdraw_requests)}")


def periodic_save():
    while True:
        time.sleep(AUTO_SAVE_INTERVAL)
        save_data()


# ============================================================
#  🌐  LANGUAGE STRINGS
# ============================================================
LANG = {
    "en": {
        # General
        "welcome":         "👋 Welcome to the Task Bot!\nEarn real money (USD) by completing tasks.",
        "select_option":   "📌 Select an option:",
        "tasks_btn":       "📋 Tasks",
        "balance_btn":     "💰 Balance",
        "withdraw_btn":    "💸 Withdraw",
        "language_btn":    "🌐 Language",
        "admin_btn":       "👑 Admin Panel",
        "cancel_btn":      "❌ Cancel",
        "back_btn":        "🔙 Back",
        "confirm_btn":     "✅ Confirm & Submit",
        "cancelled":       "❌ Cancelled. Back to Home.",
        "no_categories":   "⚠️ No task categories yet.",
        "no_tasks":        "⚠️ No tasks in this category.",
        "select_category": "📂 Select a task category:",
        "select_task":     "📌 Select a task:",

        # Balance
        "your_balance":    "💰 Your Balance: *${bal:.2f}*\n⏳ Pending submissions: *{pending_count}*",

        # Submission flow
        "task_details":    (
            "📌 *Task:* {name}\n\n"
            "📋 *Instructions:*\n{instructions}\n\n"
            "💰 *Reward:* ${reward:.2f}\n"
            "⏰ *Payment:* {payment_time}h after admin approval\n\n"
            "Press *Submit* to start."
        ),
        "submit_btn":      "✅ Submit",
        "field_prompt":    "📝 Enter *{field_name}*:",
        "confirm_preview": (
            "📋 *Review your submission:*\n\n{preview}\n\n"
            "Press ✅ Confirm & Submit — or ❌ Cancel."
        ),
        "submitted_ok":    (
            "✅ Submitted! ID: `{submission_id}`\n\n"
            "Admin will review. You'll receive *${reward:.2f}* "
            "within *{payment_time}h* of approval."
        ),

        # Reject notification
        "task_rejected_notif": (
            "❌ *Submission Rejected*\n\n"
            "Your submitted account *{username}* has been rejected."
        ),
        # Approve notification
        "task_approved_notif": (
            "✅ *Submission Approved!*\n\n"
            "Task: *{task_name}*\n"
            "You will receive *${reward:.2f}* by *{payment_due_at}*."
        ),
        # Payment notification
        "payment_notif": (
            "💰 *Payment Received!*\n\n"
            "Task: *{task_name}*\n"
            "Amount: *${amount:.2f}* added to your balance. 🎉"
        ),

        # Withdraw
        "withdraw_method":           "📲 Select withdrawal method:",
        "bkash_btn":                 "🟣 Bkash",
        "nagad_btn":                 "🟠 Nagad",
        "binance_btn":               "🟡 Binance (UID)",
        "withdraw_number":           "📞 Enter your {method} account number/UID:",
        "withdraw_amount_prompt":    "💸 Enter amount to withdraw (min ${min_amount:.2f}):",
        "withdraw_low_balance":      "❌ Insufficient balance. You have ${bal:.2f}.",
        "withdraw_min":              "❌ Minimum withdrawal for {method} is ${min_amount:.2f}.",
        "withdraw_invalid_amount":   "❌ Invalid amount. Enter a number.",
        "withdraw_invalid_binance":  "❌ Invalid Binance UID. Must be 8–10 digits.",
        "withdraw_confirm":          (
            "✅ Withdrawal Requested!\n\n"
            "💳 Method: *{method}*\n"
            "💵 Deducted: *${debit_amount:.2f}*\n"
            "📉 Fee: *${fee_amount:.3f}*\n"
            "💰 You receive: *${receive_amount:.2f}*\n\n"
            "Admin will process shortly."
        ),
        "withdraw_approved_notif":   (
            "✅ Withdrawal *approved*! 🎉\n"
            "Method: *{method}* | Amount: *${receive_amount:.2f}*\n"
            "Txn ID: `{transaction_id}`"
        ),
        "withdraw_rejected_notif":   (
            "❌ Withdrawal *rejected*.\n"
            "Amount: *${amount:.2f}* refunded to your balance."
        ),
        "withdraw_already_processed": "⚠️ Already processed.",

        # Language
        "lang_select":  "🌐 Select language:",
        "lang_set_en":  "✅ Language set to English.",
        "lang_set_bn":  "✅ Language set to বাংলা.",

        # Admin – general
        "admin_panel":              "👑 *Admin Panel*\nSelect an option:",
        "admin_invalid":            "⚠️ Invalid selection.",
        "admin_cancelled":          "❌ Cancelled.",
        "admin_already_processed":  "⚠️ Already processed.",

        # Admin Menu Buttons (for dynamic text)
        "admin_manage_categories_btn": "📂 Manage Categories",
        "admin_manage_tasks_btn":    "📌 Manage Tasks",
        "admin_manage_submissions_btn": "⏳ Manage Submissions",
        "admin_manage_withdrawals_btn": "💸 Manage Withdrawals",
        "admin_users_list_btn":      "👤 Users List",
        "admin_withdrawal_settings_btn": "⚙️ Withdrawal Settings",


        # Admin – submissions
        "admin_submissions_title":  "⏳ *Pending Submissions* ({count}):",
        "admin_no_submissions":     "⏳ No pending submissions.",
        "admin_sub_line":           "#{idx} | {task_name} | User: {user_id} | ${reward:.2f}",
        "admin_sub_detail":         (
            "📋 *Submission #{idx}*\n"
            "ID: `{submission_id}`\n"
            "User: `{user_id}`\n"
            "Task: *{task_name}*\n"
            "Reward: *${reward:.2f}*\n"
            "Payment Time: *{payment_time}h after approval*\n"
            "Submitted: _{submitted_at}_\n\n"
            "*Data:*\n{data_str}"
        ),
        "admin_approve_btn":        "✅ Approve #{idx}",
        "admin_reject_btn":         "❌ Reject #{idx}",
        "admin_approved_ok":        "✅ Approved. Reward in {payment_time}h.",
        "admin_rejected_ok":        "❌ Rejected.",

        # Admin – withdrawals
        "admin_withdrawals_title":  "💸 *Pending Withdrawals* ({count}):",
        "admin_no_withdrawals":     "💸 No pending withdrawals.",
        "admin_wd_line":            "#{idx} | {method} | ${amount:.2f} | User: {user_id}",
        "admin_wd_detail":          (
            "💸 *Withdrawal #{idx}*\n"
            "User: `{user_id}`\n"
            "Amount: *${amount:.2f}*\n"
            "Method: *{method}*\n"
            "Account: `{account}`\n"
            "Status: _{status}_"
        ),
        "admin_wd_approve_btn":     "✅ Approve WD#{idx}",
        "admin_wd_reject_btn":      "❌ Reject WD#{idx}",
        "admin_enter_txn_id":       "📝 Enter Transaction ID (or send '-' to skip):",
        "admin_wd_approved_ok":     "✅ Withdrawal approved.",
        "admin_wd_rejected_ok":     "❌ Withdrawal rejected & refunded.",

        # Admin – users
        "admin_users_title":        "👤 *Users* ({count}):",
        "admin_no_users":           "👤 No users yet.",
        "admin_user_line":          "• `{user_id}` | ${bal:.2f} | {name}",
        "admin_user_detail":        (
            "👤 *User Detail*\n"
            "ID: `{user_id}`\n"
            "Name: {name}\n"
            "Balance: *${bal:.2f}*\n"
            "Submissions: {sub_count}\n"
            "Joined: {joined}"
        ),
        "admin_edit_balance_prompt": "💰 Enter new balance for user `{user_id}` (current: ${bal:.2f}):",
        "admin_balance_updated":    "✅ Balance updated to ${bal:.2f}.",
        "admin_add_balance_prompt": "💰 Enter amount to ADD to user `{user_id}`:",
        "admin_balance_added":      "✅ Added ${amount:.2f}. New balance: ${bal:.2f}.",

        # Admin – categories
        "admin_add_category_prompt":  "📂 Enter new category name:",
        "admin_category_exists":      "⚠️ Category '{name}' already exists.",
        "admin_category_added":       "✅ Category '{name}' added.",
        "admin_no_categories_del":    "⚠️ No categories to delete.",
        "admin_select_cat_del":       "➖ Select category to delete:",
        "admin_category_deleted":     "✅ Category '{name}' deleted.",

        # Admin – tasks
        "admin_add_task_btn":         "➕ Add Task",
        "admin_delete_task_btn":      "➖ Delete Task",
        "admin_select_cat_task":      "➕ Select category for new task:",
        "admin_no_cats_for_task":     "⚠️ Create a category first.",
        "admin_enter_task_name":      "➕ Enter task name for *{category}*:",
        "admin_task_exists":          "⚠️ Task '{name}' already exists.",
        "admin_enter_reward":         "💰 Enter reward amount ($) for *{task_name}*:",
        "admin_enter_payment_time":   "⏰ Enter payment time (hours) for *{task_name}*:",
        "admin_enter_instructions":   "📋 Enter instructions for *{task_name}*:",
        "admin_enter_fields_count":   "🔢 How many submission fields for *{task_name}*? (e.g. 2)",
        "admin_enter_field_name":     "📝 Enter name for field #{num}:",
        "admin_task_added":           "✅ Task *{task_name}* added with ${reward:.2f} reward.",
        "admin_no_tasks_del":         "⚠️ No tasks to delete.",
        "admin_select_cat_del_task":  "➖ Select category:",
        "admin_select_task_del":      "➖ Select task to delete:",
        "admin_task_deleted":         "✅ Task '{name}' deleted.",

        # Admin – withdraw settings
        "admin_wd_settings_title":    "⚙️ *Withdrawal Settings:*\n\n{settings}\n\nSelect method to edit:",
        "admin_wd_setting_item":      "• *{method}*: min ${min:.2f}, fee {fee}",
        "admin_enter_min":            "Enter new min amount for *{method}*:",
        "admin_enter_fee":            "Enter fee value for *{method}* (e.g. 0.10 for 10% or 0.025 flat):",
        "admin_wd_updated":           "✅ Settings updated for {method}.",
        "admin_invalid_number":       "❌ Invalid number. Please enter a valid number.",

        # Admin – category management buttons
        "admin_add_category_btn": "➕ Add Category",
        "admin_delete_category_btn": "➖ Delete Category",

        # Admin – task management title
        "admin_category_management_title": "📂 *Category Management*",
        "admin_task_management_title":     "📌 *Task Management*",

        # Admin – user action buttons
        "admin_set_balance_btn": "✏️ Set Balance",
        "admin_add_balance_btn": "➕ Add Balance",
    },

    "bn": {
        "welcome":         "👋 Task Bot-এ স্বাগতম!\nটাস্ক করে আসল ডলার উপার্জন করুন।",
        "select_option":   "📌 একটি অপশন বেছে নিন:",
        "tasks_btn":       "📋 টাস্ক",
        "balance_btn":     "💰 ব্যালেন্স",
        "withdraw_btn":    "💸 উইথড্র",
        "language_btn":    "🌐 ভাষা",
        "admin_btn":       "👑 এডমিন প্যানেল",
        "cancel_btn":      "❌ বাতিল",
        "back_btn":        "🔙 ফিরে যান",
        "confirm_btn":     "✅ নিশ্চিত করে জমা দিন",
        "cancelled":       "❌ বাতিল হয়েছে। হোমে ফিরুন।",
        "no_categories":   "⚠️ এখনো কোনো ক্যাটাগরি নেই।",
        "no_tasks":        "⚠️ এই ক্যাটাগরিতে কোনো টাস্ক নেই।",
        "select_category": "📂 একটি ক্যাটাগরি বেছে নিন:",
        "select_task":     "📌 একটি টাস্ক বেছে নিন:",
        "your_balance":    "💰 আপনার ব্যালেন্স: *${bal:.2f}*\n⏳ পেন্ডিং সাবমিশন: *{pending_count}*",
        "task_details":    (
            "📌 *টাস্ক:* {name}\n\n"
            "📋 *নির্দেশনা:*\n{instructions}\n\n"
            "💰 *পুরস্কার:* ${reward:.2f}\n"
            "⏰ *পেমেন্ট:* এডমিন অ্যাপ্রুভের {payment_time} ঘণ্টা পর\n\n"
            "Submit চাপুন শুরু করতে।"
        ),
        "submit_btn":      "✅ জমা দিন",
        "field_prompt":    "📝 লিখুন *{field_name}*:",
        "confirm_preview": (
            "📋 *আপনার সাবমিশন রিভিউ করুন:*\n\n{preview}\n\n"
            "✅ নিশ্চিত করে জমা দিন — অথবা ❌ বাতিল করুন।"
        ),
        "submitted_ok":    (
            "✅ জমা হয়েছে! ID: `{submission_id}`\n\n"
            "এডমিন রিভিউ করবেন। অ্যাপ্রুভের *{payment_time} ঘণ্টা* পরে "
            "*${reward:.2f}* পাবেন।"
        ),
        "task_rejected_notif": (
            "❌ *সাবমিশন রিজেক্ট হয়েছে*\n\n"
            "আপনার সাবমিট করা অ্যাকাউন্ট *{username}* রিজেক্ট হয়েছে।"
        ),
        "task_approved_notif": (
            "✅ *সাবমিশন অ্যাপ্রুভ হয়েছে!*\n\n"
            "টাস্ক: *{task_name}*\n"
            "*{payment_due_at}* এর মধ্যে *${reward:.2f}* পাবেন।"
        ),
        "payment_notif": (
            "💰 *পেমেন্ট পেয়েছেন!*\n\n"
            "টাস্ক: *{task_name}*\n"
            "পরিমাণ: *${amount:.2f}* ব্যালেন্সে যোগ হয়েছে। 🎉"
        ),
        "withdraw_method":           "📲 উইথড্র পদ্ধতি বেছে নিন:",
        "bkash_btn":                 "🟣 বিকাশ",
        "nagad_btn":                 "🟠 নগদ",
        "binance_btn":               "🟡 Binance (UID)",
        "withdraw_number":           "📞 আপনার {method} অ্যাকাউন্ট নম্বর/UID লিখুন:",
        "withdraw_amount_prompt":    "💸 উইথড্র পরিমাণ লিখুন (সর্বনিম্ন ${min_amount:.2f}):",
        "withdraw_low_balance":      "❌ পর্যাপ্ত ব্যালেন্স নেই। আপনার আছে ${bal:.2f}।",
        "withdraw_min":              "❌ {method} এর সর্বনিম্ন উইথড্র ${min_amount:.2f}।",
        "withdraw_invalid_amount":   "❌ অবৈধ পরিমাণ। একটি সংখ্যা লিখুন।",
        "withdraw_invalid_binance":  "❌ অবৈধ Binance UID। ৮-১০ ডিজিট হতে হবে।",
        "withdraw_confirm":          (
            "✅ উইথড্র রিকোয়েস্ট হয়েছে!\n\n"
            "💳 পদ্ধতি: *{method}*\n"
            "💵 কাটা হবে: *${debit_amount:.2f}*\n"
            "📉 ফি: *${fee_amount:.3f}*\n"
            "💰 পাবেন: *${receive_amount:.2f}*\n\n"
            "এডমিন শীঘ্রই প্রসেস করবেন।"
        ),
        "withdraw_approved_notif":   (
            "✅ উইথড্র *অ্যাপ্রুভ*! 🎉\n"
            "পদ্ধতি: *{method}* | পরিমাণ: *${receive_amount:.2f}*\n"
            "Txn ID: `{transaction_id}`"
        ),
        "withdraw_rejected_notif":   (
            "❌ উইথড্র *রিজেক্ট*।\n"
            "পরিমাণ *${amount:.2f}* ব্যালেন্সে ফেরত।"
        ),
        "withdraw_already_processed": "⚠️ ইতিমধ্যে প্রসেস হয়েছে।",
        "lang_select":  "🌐 ভাষা বেছে নিন:",
        "lang_set_en":  "✅ ভাষা English সেট হয়েছে।",
        "lang_set_bn":  "✅ ভাষা বাংলায় সেট হয়েছে।",
        "admin_panel":              "👑 *এডমিন প্যানেল*\nএকটি অপশন বেছে নিন:",
        "admin_invalid":            "⚠️ অবৈধ নির্বাচন।",
        "admin_cancelled":          "❌ বাতিল।",
        "admin_already_processed":  "⚠️ ইতিমধ্যে প্রসেস হয়েছে।",

        # Admin Menu Buttons (for dynamic text)
        "admin_manage_categories_btn": "📂 ক্যাটাগরি ম্যানেজ করুন",
        "admin_manage_tasks_btn":    "📌 টাস্ক ম্যানেজ করুন",
        "admin_manage_submissions_btn": "⏳ সাবমিশন ম্যানেজ করুন",
        "admin_manage_withdrawals_btn": "💸 উইথড্র ম্যানেজ করুন",
        "admin_users_list_btn":      "👤 ইউজার লিস্ট",
        "admin_withdrawal_settings_btn": "⚙️ উইথড্র সেটিংস",

        "admin_submissions_title":  "⏳ *পেন্ডিং সাবমিশন* ({count}):",
        "admin_no_submissions":     "⏳ কোনো পেন্ডিং সাবমিশন নেই।",
        "admin_sub_line":           "#{idx} | {task_name} | ইউজার: {user_id} | ${reward:.2f}",
        "admin_sub_detail":         (
            "📋 *সাবমিশন #{idx}*\n"
            "ID: `{submission_id}`\n"
            "ইউজার: `{user_id}`\n"
            "টাস্ক: *{task_name}*\n"
            "পুরস্কার: *${reward:.2f}*\n"
            "পেমেন্ট সময়: *অ্যাপ্রুভের {payment_time}ঘণ্টা পর*\n"
            "জমার সময়: _{submitted_at}_\n\n"
            "*ডেটা:*\n{data_str}"
        ),
        "admin_approve_btn":        "✅ Approve #{idx}",
        "admin_reject_btn":         "❌ Reject #{idx}",
        "admin_approved_ok":        "✅ অ্যাপ্রুভ হয়েছে। {payment_time}ঘণ্টা পর পেমেন্ট।",
        "admin_rejected_ok":        "❌ রিজেক্ট হয়েছে।",
        "admin_withdrawals_title":  "💸 *পেন্ডিং উইথড্র* ({count}):",
        "admin_no_withdrawals":     "💸 কোনো পেন্ডিং উইথড্র নেই।",
        "admin_wd_line":            "#{idx} | {method} | ${amount:.2f} | ইউজার: {user_id}",
        "admin_wd_detail":          (
            "💸 *উইথড্র #{idx}*\n"
            "ইউজার: `{user_id}`\n"
            "পরিমাণ: *${amount:.2f}*\n"
            "পদ্ধতি: *{method}*\n"
            "অ্যাকাউন্ট: `{account}`\n"
            "স্ট্যাটাস: _{status}_"
        ),
        "admin_wd_approve_btn":     "✅ Approve WD#{idx}",
        "admin_wd_reject_btn":      "❌ Reject WD#{idx}",
        "admin_enter_txn_id":       "📝 Transaction ID লিখুন (না থাকলে '-' পাঠান):",
        "admin_wd_approved_ok":     "✅ উইথড্র অ্যাপ্রুভ হয়েছে।",
        "admin_wd_rejected_ok":     "❌ উইথড্র রিজেক্ট ও রিফান্ড হয়েছে।",
        "admin_users_title":        "👤 *ইউজার* ({count}):",
        "admin_no_users":           "👤 এখনো কোনো ইউজার নেই।",
        "admin_user_line":          "• `{user_id}` | ${bal:.2f} | {name}",
        "admin_user_detail":        (
            "👤 *ইউজার বিবরণ*\n"
            "ID: `{user_id}`\n"
            "নাম: {name}\n"
            "ব্যালেন্স: *${bal:.2f}*\n"
            "সাবমিশন: {sub_count}\n"
            "যোগ দিয়েছেন: {joined}"
        ),
        "admin_edit_balance_prompt": "💰 ইউজার `{user_id}` এর নতুন ব্যালেন্স লিখুন (বর্তমান: ${bal:.2f}):",
        "admin_balance_updated":    "✅ ব্যালেন্স ${bal:.2f} আপডেট হয়েছে।",
        "admin_add_balance_prompt": "💰 ইউজার `{user_id}` কে যোগ করার পরিমাণ লিখুন:",
        "admin_balance_added":      "✅ ${amount:.2f} যোগ হয়েছে। নতুন ব্যালেন্স: ${bal:.2f}।",
        "admin_add_category_prompt":  "📂 নতুন ক্যাটাগরির নাম লিখুন:",
        "admin_category_exists":      "⚠️ ক্যাটাগরি '{name}' আগে থেকেই আছে।",
        "admin_category_added":       "✅ ক্যাটাগরি '{name}' যোগ হয়েছে।",
        "admin_no_categories_del":    "⚠️ মুছার মতো কোনো ক্যাটাগরি নেই।",
        "admin_select_cat_del":       "➖ মুছার জন্য ক্যাটাগরি বেছে নিন:",
        "admin_category_deleted":     "✅ ক্যাটাগরি '{name}' মুছা হয়েছে।",

        "admin_add_task_btn":         "➕ টাস্ক যোগ করুন",
        "admin_delete_task_btn":      "➖ টাস্ক মুছুন",
        "admin_select_cat_task":      "➕ নতুন টাস্কের জন্য ক্যাটাগরি বেছে নিন:",
        "admin_no_cats_for_task":     "⚠️ আগে একটি ক্যাটাগরি তৈরি করুন।",
        "admin_enter_task_name":      "➕ *{category}* এর জন্য টাস্কের নাম লিখুন:",
        "admin_task_exists":          "⚠️ টাস্ক '{name}' আগে থেকেই আছে।",
        "admin_enter_reward":         "💰 *{task_name}* এর পুরস্কার পরিমাণ ($) লিখুন:",
        "admin_enter_payment_time":   "⏰ *{task_name}* এর পেমেন্ট সময় (ঘণ্টা) লিখুন:",
        "admin_enter_instructions":   "📋 *{task_name}* এর নির্দেশনা লিখুন:",
        "admin_enter_fields_count":   "🔢 *{task_name}* এর জন্য কতটি ফিল্ড লাগবে?",
        "admin_enter_field_name":     "📝 #{num} নং ফিল্ডের নাম লিখুন:",
        "admin_task_added":           "✅ টাস্ক *{task_name}* যোগ হয়েছে ${reward:.2f} পুরস্কার সহ।",
        "admin_no_tasks_del":         "⚠️ মুছার মতো কোনো টাস্ক নেই।",
        "admin_select_cat_del_task":  "➖ ক্যাটাগরি বেছে নিন:",
        "admin_select_task_del":      "➖ মুছার জন্য টাস্ক বেছে নিন:",
        "admin_task_deleted":         "✅ টাস্ক '{name}' মুছা হয়েছে।",
        "admin_wd_settings_title":    "⚙️ *উইথড্র সেটিংস:*\n\n{settings}\n\nএডিট করতে একটি পদ্ধতি বেছে নিন:",
        "admin_wd_setting_item":      "• *{method}*: সর্বনিম্ন ${min:.2f}, ফি {fee}",
        "admin_enter_min":            "*{method}* এর জন্য নতুন সর্বনিম্ন পরিমাণ লিখুন:",
        "admin_enter_fee":            "*{method}* এর ফি লিখুন (যেমন ১০% এর জন্য ০.১০):",
        "admin_wd_updated":           "✅ {method} এর সেটিংস আপডেট হয়েছে।",
        "admin_invalid_number":       "❌ অবৈধ সংখ্যা। একটি বৈধ সংখ্যা লিখুন।",

        # Admin – category management buttons
        "admin_add_category_btn": "➕ ক্যাটাগরি যোগ করুন",
        "admin_delete_category_btn": "➖ ক্যাটাগরি মুছুন",

        # Admin – task management title
        "admin_category_management_title": "📂 *ক্যাটাগরি ম্যানেজমেন্ট*",
        "admin_task_management_title":     "📌 *টাস্ক ম্যানেজমেন্ট*",

        # Admin – user action buttons
        "admin_set_balance_btn": "✏️ ব্যালেন্স সেট করুন",
        "admin_add_balance_btn": "➕ ব্যালেন্স যোগ করুন",
    }
}


# ============================================================
#  🔧  HELPERS
# ============================================================
def t(uid, key, **kw):
    lang = user_lang.get(str(uid), "en")
    text = LANG[lang].get(key) or LANG["en"].get(key, key)
    return text.format(**kw) if kw else text

def is_admin(uid):
    return int(uid) in ADMIN_IDS

def get_balance(uid):
    return float(user_balance.get(str(uid), 0.0))

def set_balance(uid, amount):
    user_balance[str(uid)] = round(float(amount), 4)
    save_data()

def add_balance(uid, amount):
    set_balance(uid, get_balance(uid) + float(amount))

def deduct_balance(uid, amount):
    current_balance = get_balance(uid)
    new_balance = max(0.0, current_balance - float(amount)) # নিশ্চিত করুন ব্যালেন্স 0 এর নিচে না যায়
    user_balance[str(uid)] = round(new_balance, 4)
    save_data()

def get_state(uid):
    s = user_state.get(str(uid), {"state": "home", "data": {}})
    if not isinstance(s, dict): # ডেটা করাপ্ট হলে ডিফল্ট সেট করুন
        s = {"state": "home", "data": {}}
    if not s.get("state"):
        s["state"] = "home"
    if not isinstance(s.get("data"), dict): # ডেটা করাপ্ট হলে ডিফল্ট সেট করুন
        s["data"] = {}
    return s

def set_state(uid, state, data=None):
    user_state[str(uid)] = {"state": state, "data": data or {}}
    save_data()

def clear_state(uid):
    if str(uid) in user_state:
        del user_state[str(uid)]
        save_data()

def get_pending_count(uid):
    return sum(1 for s in pending_submissions
               if s["user_id"] == int(uid) and s["status"] == "pending")

def find_task(task_name):
    for cat, tasks in tasks_data.items():
        if task_name in tasks:
            return cat, tasks[task_name]
    return None, None

def fee_display(method):
    s = withdraw_settings.get(method, {})
    if s.get("fee_type") == "percentage":
        return f"{s['fee_value']*100:.0f}%"
    return f"${s.get('fee_value', 0):.3f} flat"

def calc_fee(method, amount):
    s = withdraw_settings.get(method, {})
    fv = s.get("fee_value", 0)
    fee = amount * fv if s.get("fee_type") == "percentage" else fv
    return round(fee, 4), round(amount - fee, 4)

def now_iso():
    return datetime.datetime.now().isoformat()

def fmt_dt(iso_str):
    if not iso_str:
        return "—"
    try:
        return datetime.datetime.fromisoformat(iso_str).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return iso_str

def safe_send(chat_id, text, **kw):
    try:
        bot.send_message(chat_id, text, **kw)
    except Exception as e:
        print(f"[send error] {chat_id}: {e}")

def escape_markdown(text):
    """Escapes markdown special characters for Telegram messages."""
    # List of special characters that need to be escaped in MarkdownV2
    # _, *, [, ], (, ), ~, `, >, #, +, -, =, |, {, }, ., !
    escape_chars = r'_*[]()~`>#+-=|{}.!'
    return re.sub(r'([%s])' % re.escape(escape_chars), r'\\\1', text)

# ============================================================
#  🎹  KEYBOARDS
# ============================================================
def home_kb(uid):
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(KeyboardButton(t(uid, "tasks_btn")), KeyboardButton(t(uid, "balance_btn")))
    kb.row(KeyboardButton(t(uid, "withdraw_btn")), KeyboardButton(t(uid, "language_btn")))
    if is_admin(uid):
        kb.row(KeyboardButton(t(uid, "admin_btn")))
    return kb

def cancel_kb(uid):
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.add(KeyboardButton(t(uid, "cancel_btn")))
    return kb

def confirm_cancel_kb(uid):
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(KeyboardButton(t(uid, "confirm_btn")), KeyboardButton(t(uid, "cancel_btn")))
    return kb

def cat_kb(uid):
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    for cat in tasks_data:
        kb.add(KeyboardButton(cat))
    kb.add(KeyboardButton(t(uid, "cancel_btn")))
    return kb

def tasks_kb(uid, category):
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    for tname in tasks_data.get(category, {}):
        kb.add(KeyboardButton(f"👉 {tname}"))
    kb.add(KeyboardButton(t(uid, "cancel_btn")))
    return kb

def submit_cancel_kb(uid):
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(KeyboardButton(t(uid, "submit_btn")), KeyboardButton(t(uid, "cancel_btn")))
    return kb

def method_kb(uid):
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(KeyboardButton(t(uid, "bkash_btn")), KeyboardButton(t(uid, "nagad_btn")))
    kb.add(KeyboardButton(t(uid, "binance_btn")))
    kb.add(KeyboardButton(t(uid, "cancel_btn")))
    return kb

def lang_kb():
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(KeyboardButton("🇬🇧 English"), KeyboardButton("🇧🇩 বাংলা"))
    return kb

# --- Admin keyboards ---
def admin_main_kb(uid):
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.add(KeyboardButton(t(uid, "admin_manage_categories_btn")))
    kb.add(KeyboardButton(t(uid, "admin_manage_tasks_btn")))
    kb.add(KeyboardButton(t(uid, "admin_manage_submissions_btn")))
    kb.add(KeyboardButton(t(uid, "admin_manage_withdrawals_btn")))
    kb.add(KeyboardButton(t(uid, "admin_users_list_btn")))
    kb.add(KeyboardButton(t(uid, "admin_withdrawal_settings_btn")))
    kb.add(KeyboardButton(t(uid, "cancel_btn")))
    return kb

def admin_cat_kb(uid):
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.add(KeyboardButton(t(uid, "admin_add_category_btn")))
    kb.add(KeyboardButton(t(uid, "admin_delete_category_btn")))
    kb.add(KeyboardButton(t(uid, "cancel_btn")))
    return kb

def admin_task_kb(uid):
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.add(KeyboardButton(t(uid, "admin_add_task_btn")))
    kb.add(KeyboardButton(t(uid, "admin_delete_task_btn")))
    kb.add(KeyboardButton(t(uid, "cancel_btn")))
    return kb

def admin_sub_action_kb(uid, idx):
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(
        KeyboardButton(t(uid, "admin_approve_btn", idx=idx)),
        KeyboardButton(t(uid, "admin_reject_btn",  idx=idx))
    )
    kb.add(KeyboardButton(t(uid, "cancel_btn")))
    return kb

def admin_wd_action_kb(uid, idx):
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(
        KeyboardButton(t(uid, "admin_wd_approve_btn", idx=idx)),
        KeyboardButton(t(uid, "admin_wd_reject_btn",  idx=idx))
    )
    kb.add(KeyboardButton(t(uid, "cancel_btn")))
    return kb

def admin_wd_settings_kb(uid):
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    for m in withdraw_settings:
        kb.add(KeyboardButton(m))
    kb.add(KeyboardButton(t(uid, "cancel_btn")))
    return kb

def categories_choice_kb(uid):
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    for cat in tasks_data:
        kb.add(KeyboardButton(cat))
    kb.add(KeyboardButton(t(uid, "cancel_btn")))
    return kb

def user_action_kb(uid):
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.add(KeyboardButton(t(uid, "admin_set_balance_btn")))
    kb.add(KeyboardButton(t(uid, "admin_add_balance_btn")))
    kb.add(KeyboardButton(t(uid, "cancel_btn")))
    return kb


# ============================================================
#  🏠  SEND HOME
# ============================================================
def send_home(uid, extra=None):
    clear_state(uid)
    bot.send_message(uid, extra or t(uid, "select_option"), reply_markup=home_kb(uid), parse_mode="Markdown")


# ============================================================
#  ⏰  PAYMENT CHECKER  (runs every 60 seconds)
# ============================================================
def payment_checker():
    while True:
        time.sleep(60)
        now = datetime.datetime.now()
        changed = False
        for sub in pending_submissions:
            if sub["status"] == "approved" and not sub.get("paid") and sub.get("payment_due_at"):
                try:
                    due = datetime.datetime.fromisoformat(sub["payment_due_at"])
                except Exception:
                    # Log error for malformed date
                    print(f"Error parsing payment_due_at for submission {sub.get('submission_id')}: {sub.get('payment_due_at')}")
                    continue
                if now >= due:
                    add_balance(sub["user_id"], sub["reward"])
                    sub["paid"] = True
                    changed = True
                    safe_send(
                        sub["user_id"],
                        t(sub["user_id"], "payment_notif",
                          task_name=escape_markdown(sub["task_name"]),
                          amount=sub["reward"]),
                        parse_mode="Markdown"
                    )
        if changed:
            save_data()


# ============================================================
#  🚀  /start
# ============================================================
@bot.message_handler(commands=["start"])
def cmd_start(message):
    uid = message.from_user.id
    clear_state(uid)

    if str(uid) not in user_profiles:
        user_profiles[str(uid)] = {
            "name":      message.from_user.full_name or "Unknown",
            "username":  message.from_user.username or "",
            "joined_at": now_iso()
        }
        user_balance.setdefault(str(uid), 0.0)
        save_data()
    user_balance.setdefault(str(uid), 0.0) # Ensure balance is set even if profile existed
    bot.send_message(uid, t(uid, "welcome"), reply_markup=home_kb(uid), parse_mode="Markdown")


# ============================================================
#  🧠  CENTRAL ROUTER
# ============================================================
@bot.message_handler(func=lambda m: True)
def router(message):
    uid  = message.from_user.id
    text = (message.text or "").strip()

    # Always ensure user profile and balance exist for any incoming message
    if str(uid) not in user_profiles:
        user_profiles[str(uid)] = {
            "name":      message.from_user.full_name or "Unknown",
            "username":  message.from_user.username or "",
            "joined_at": now_iso()
        }
        user_balance.setdefault(str(uid), 0.0)
        save_data()
    user_balance.setdefault(str(uid), 0.0)

    st    = get_state(uid)
    state = st["state"]
    data  = st["data"]

    # --- Global cancel ---
    if text == t(uid, "cancel_btn"):
        send_home(uid, t(uid, "cancelled"))
        return

    # ===================== HOME BUTTONS =====================
    if state == "home":
        if text == t(uid, "tasks_btn"):
            handle_tasks(uid)
            return
        elif text == t(uid, "balance_btn"):
            handle_balance(uid)
            return
        elif text == t(uid, "withdraw_btn"):
            handle_withdraw_start(uid)
            return
        elif text == t(uid, "language_btn"):
            bot.send_message(uid, t(uid, "lang_select"), reply_markup=lang_kb())
            set_state(uid, "lang")
            return
        elif text == t(uid, "admin_btn") and is_admin(uid):
            bot.send_message(uid, t(uid, "admin_panel"), reply_markup=admin_main_kb(uid), parse_mode="Markdown")
            set_state(uid, "admin_main")
            return
        else:
            send_home(uid) # Fallback to home if unrecognized command in home state
            return

    # ===================== LANGUAGE ========================
    if state == "lang":
        if "English" in text:
            user_lang[str(uid)] = "en"
            save_data()
            send_home(uid, t(uid, "lang_set_en"))
            return
        elif "বাংলা" in text:
            user_lang[str(uid)] = "bn"
            save_data()
            send_home(uid, t(uid, "lang_set_bn"))
            return
        else:
            bot.send_message(uid, t(uid, "admin_invalid"), reply_markup=lang_kb())
            # Stay in "lang" state
            return

    # ===================== TASK FLOW =======================
    if state == "select_category":
        if text in tasks_data:
            tasks = tasks_data[text]
            if not tasks:
                bot.send_message(uid, t(uid, "no_tasks"), reply_markup=home_kb(uid))
                clear_state(uid)
                return
            bot.send_message(uid, t(uid, "select_task"), reply_markup=tasks_kb(uid, text))
            set_state(uid, "select_task", {"category": text})
            return
        else:
            bot.send_message(uid, t(uid, "admin_invalid"), reply_markup=cat_kb(uid))
            # Stay in "select_category" state
            return

    if state == "select_task":
        cat = data.get("category")
        task_name = text.replace("👉 ", "").strip() # Handle both "👉 Task Name" and "Task Name"
        task = tasks_data.get(cat, {}).get(task_name)
        if task:
            bot.send_message(
                uid,
                t(uid, "task_details",
                  name=escape_markdown(task_name),
                  instructions=escape_markdown(task["instructions"]),
                  reward=task["reward"],
                  payment_time=task["payment_time_hours"]),
                reply_markup=submit_cancel_kb(uid),
                parse_mode="Markdown"
            )
            set_state(uid, "task_info", {"category": cat, "task_name": task_name})
            return
        else:
            bot.send_message(uid, t(uid, "admin_invalid"), reply_markup=tasks_kb(uid, cat))
            # Stay in "select_task" state
            return

    if state == "task_info":
        if text == t(uid, "submit_btn"):
            cat       = data["category"]
            task_name = data["task_name"]
            task      = tasks_data.get(cat, {}).get(task_name)
            if not task:
                send_home(uid)
                return
            fields = task.get("submission_fields", [])
            if not fields:
                preview = "_(no extra fields required)_"
                bot.send_message(uid,
                    t(uid, "confirm_preview", preview=escape_markdown(preview)),
                    reply_markup=confirm_cancel_kb(uid),
                    parse_mode="Markdown")
                set_state(uid, "task_confirm", {
                    "category": cat,
                    "task_name": task_name,
                    "submitted_data": {},
                })
            else:
                bot.send_message(uid,
                    t(uid, "field_prompt", field_name=escape_markdown(fields[0])),
                    reply_markup=cancel_kb(uid),
                    parse_mode="Markdown")
                set_state(uid, "task_fill_fields", {
                    "category": cat,
                    "task_name": task_name,
                    "fields": fields,
                    "field_idx": 0,
                    "submitted_data": {}
                })
            return
        else:
            # If not 'Submit', assume they want to go back home
            send_home(uid, t(uid, "admin_invalid"))
            return

    if state == "task_fill_fields":
        fields    = data["fields"]
        idx       = data["field_idx"]
        submitted = data["submitted_data"]
        cat       = data["category"]
        task_name = data["task_name"]

        submitted[fields[idx]] = text
        idx += 1

        if idx < len(fields):
            data["field_idx"]    = idx
            data["submitted_data"] = submitted
            bot.send_message(uid,
                t(uid, "field_prompt", field_name=escape_markdown(fields[idx])),
                reply_markup=cancel_kb(uid),
                parse_mode="Markdown")
            set_state(uid, "task_fill_fields", data)
            return
        else:
            preview = "\n".join(f"• *{escape_markdown(k)}*: `{escape_markdown(str(v))}`" for k, v in submitted.items())
            bot.send_message(uid,
                t(uid, "confirm_preview", preview=preview),
                reply_markup=confirm_cancel_kb(uid),
                parse_mode="Markdown")
            set_state(uid, "task_confirm", {
                "category": cat,
                "task_name": task_name,
                "submitted_data": submitted,
            })
            return

    if state == "task_confirm":
        if text == t(uid, "confirm_btn"):
            cat       = data["category"]
            task_name = data["task_name"]
            task      = tasks_data.get(cat, {}).get(task_name)
            if not task:
                send_home(uid)
                return
            sub_id = str(uuid.uuid4())[:8].upper()
            sub = {
                "submission_id":  sub_id,
                "user_id":        uid,
                "task_name":      task_name,
                "submitted_data": data.get("submitted_data", {}),
                "submitted_at":   now_iso(),
                "reward":         task["reward"],
                "payment_time_hours": task["payment_time_hours"],
                "status":         "pending",
                "payment_due_at": None,
                "paid":           False
            }
            pending_submissions.append(sub)
            save_data()

            bot.send_message(uid,
                t(uid, "submitted_ok",
                  submission_id=sub_id,
                  reward=task["reward"],
                  payment_time=task["payment_time_hours"]),
                reply_markup=home_kb(uid),
                parse_mode="Markdown")
            clear_state(uid)

            # Alert admins
            data_str = "\n".join(f"• {escape_markdown(k)}: `{escape_markdown(str(v))}`" for k, v in sub["submitted_data"].items()) or "—"
            alert = (
                f"🔔 *New Submission*\n"
                f"ID: `{sub_id}`\n"
                f"User: `{uid}`\n"
                f"Task: *{escape_markdown(task_name)}*\n"
                f"Reward: *${task['reward']:.2f}*\n\n"
                f"*Data:*\n{data_str}"
            )
            for aid in ADMIN_IDS:
                safe_send(aid, alert, parse_mode="Markdown")
            return
        else:
            send_home(uid, t(uid, "admin_invalid")) # If not 'Confirm', assume cancel.
            return

    # ===================== WITHDRAW FLOW ===================
    if state == "withdraw_method":
        method_map = {
            t(uid, "bkash_btn"):   "Bkash",
            t(uid, "nagad_btn"):   "Nagad",
            t(uid, "binance_btn"): "Binance",
        }
        method = method_map.get(text)
        if not method:
            bot.send_message(uid, t(uid, "admin_invalid"), reply_markup=method_kb(uid))
            return # Stay in "withdraw_method" state
        s = withdraw_settings.get(method, {})
        bot.send_message(uid,
            t(uid, "withdraw_number", method=method),
            reply_markup=cancel_kb(uid))
        set_state(uid, "withdraw_account", {"method": method, "min": s.get("min_amount", 0)})
        return

    if state == "withdraw_account":
        method  = data["method"]
        account = text.strip()
        if method == "Binance" and not (account.isdigit() and 8 <= len(account) <= 10):
            bot.send_message(uid, t(uid, "withdraw_invalid_binance"), reply_markup=cancel_kb(uid))
            return # Stay in "withdraw_account" state
        s = withdraw_settings.get(method, {})
        bot.send_message(uid,
            t(uid, "withdraw_amount_prompt", min_amount=s.get("min_amount", 0)),
            reply_markup=cancel_kb(uid))
        set_state(uid, "withdraw_amount", {"method": method, "account": account})
        return

    if state == "withdraw_amount":
        method  = data["method"]
        account = data["account"]
        try:
            amount = float(text)
        except ValueError:
            bot.send_message(uid, t(uid, "withdraw_invalid_amount"), reply_markup=cancel_kb(uid))
            return # Stay in "withdraw_amount" state
        s   = withdraw_settings.get(method, {})
        bal = get_balance(uid)
        if amount < s.get("min_amount", 0):
            bot.send_message(uid, t(uid, "withdraw_min", method=method, min_amount=s["min_amount"]), reply_markup=cancel_kb(uid))
            return # Stay in "withdraw_amount" state
        if amount > bal:
            bot.send_message(uid, t(uid, "withdraw_low_balance", bal=bal), reply_markup=cancel_kb(uid))
            return # Stay in "withdraw_amount" state

        fee, receive = calc_fee(method, amount)
        deduct_balance(uid, amount)
        
        req_id = str(uuid.uuid4())[:8].upper()
        req = {
            "request_id":     req_id,
            "user_id":        uid,
            "amount":         amount,
            "method":         method,
            "account":        account,
            "request_time":   now_iso(),
            "status":         "pending",
            "transaction_id": None,
            "admin_reason":   None
        }
        withdraw_requests.append(req)
        save_data()
        bot.send_message(uid,
            t(uid, "withdraw_confirm",
              method=method,
              debit_amount=amount,
              fee_amount=fee,
              receive_amount=receive),
            reply_markup=home_kb(uid),
            parse_mode="Markdown")
        clear_state(uid)
        for aid in ADMIN_IDS:
            safe_send(aid,
                f"🔔 *New Withdrawal*\nID: `{req_id}`\nUser: `{uid}`\n"
                f"Method: *{method}*\nAccount: `{escape_markdown(account)}`\nAmount: *${amount:.2f}*",
                parse_mode="Markdown")
        return

    # ===================== ADMIN FLOW ======================
    if not is_admin(uid):
        send_home(uid, t(uid, "admin_invalid"))
        return

    # --- Admin main menu ---
    if state == "admin_main":
        if text == t(uid, "admin_manage_categories_btn"):
            bot.send_message(uid, t(uid, "admin_category_management_title"), reply_markup=admin_cat_kb(uid), parse_mode="Markdown")
            set_state(uid, "admin_cats")
            return
        elif text == t(uid, "admin_manage_tasks_btn"):
            bot.send_message(uid, t(uid, "admin_task_management_title"), reply_markup=admin_task_kb(uid), parse_mode="Markdown")
            set_state(uid, "admin_tasks")
            return
        elif text == t(uid, "admin_manage_submissions_btn"):
            show_admin_submissions(uid)
            return
        elif text == t(uid, "admin_manage_withdrawals_btn"):
            show_admin_withdrawals(uid)
            return
        elif text == t(uid, "admin_users_list_btn"):
            show_admin_users(uid)
            return
        elif text == t(uid, "admin_withdrawal_settings_btn"):
            show_wd_settings(uid)
            return
        else:
            bot.send_message(uid, t(uid, "admin_invalid"), reply_markup=admin_main_kb(uid))
            # Stay in "admin_main" state
            return

    # --- Admin categories ---
    if state == "admin_cats":
        if text == t(uid, "admin_add_category_btn"):
            bot.send_message(uid, t(uid, "admin_add_category_prompt"), reply_markup=cancel_kb(uid))
            set_state(uid, "admin_cat_add")
            return
        elif text == t(uid, "admin_delete_category_btn"):
            if not tasks_data:
                bot.send_message(uid, t(uid, "admin_no_categories_del"), reply_markup=admin_cat_kb(uid))
            else:
                bot.send_message(uid, t(uid, "admin_select_cat_del"), reply_markup=categories_choice_kb(uid))
                set_state(uid, "admin_cat_del")
            return
        else:
            bot.send_message(uid, t(uid, "admin_invalid"), reply_markup=admin_cat_kb(uid))
            # Stay in "admin_cats" state
            return

    if state == "admin_cat_add":
        name = text.strip()
        if name in tasks_data:
            bot.send_message(uid, t(uid, "admin_category_exists", name=escape_markdown(name)), reply_markup=admin_cat_kb(uid), parse_mode="Markdown")
            set_state(uid, "admin_cats")
            return
        else:
            tasks_data[name] = {}
            save_data()
            bot.send_message(uid, t(uid, "admin_category_added", name=escape_markdown(name)), reply_markup=admin_cat_kb(uid), parse_mode="Markdown")
            set_state(uid, "admin_cats")
            return

    if state == "admin_cat_del":
        if text in tasks_data:
            del tasks_data[text]
            save_data()
            bot.send_message(uid, t(uid, "admin_category_deleted", name=escape_markdown(text)), reply_markup=admin_cat_kb(uid), parse_mode="Markdown")
            set_state(uid, "admin_cats")
            return
        else:
            bot.send_message(uid, t(uid, "admin_invalid"), reply_markup=categories_choice_kb(uid))
            # Stay in "admin_cat_del" state
            return

    # --- Admin tasks ---
    if state == "admin_tasks":
        if text == t(uid, "admin_add_task_btn"):
            if not tasks_data:
                bot.send_message(uid, t(uid, "admin_no_cats_for_task"), reply_markup=admin_task_kb(uid))
            else:
                bot.send_message(uid, t(uid, "admin_select_cat_task"), reply_markup=categories_choice_kb(uid))
                set_state(uid, "admin_task_add_cat")
            return
        elif text == t(uid, "admin_delete_task_btn"):
            if not any(tasks_data.values()): # Check if any task exists in any category
                bot.send_message(uid, t(uid, "admin_no_tasks_del"), reply_markup=admin_task_kb(uid))
            else:
                bot.send_message(uid, t(uid, "admin_select_cat_del_task"), reply_markup=categories_choice_kb(uid))
                set_state(uid, "admin_task_del_cat")
            return
        else:
            bot.send_message(uid, t(uid, "admin_invalid"), reply_markup=admin_task_kb(uid))
            # Stay in "admin_tasks" state
            return

    if state == "admin_task_add_cat":
        if text in tasks_data:
            bot.send_message(uid, t(uid, "admin_enter_task_name", category=escape_markdown(text)), reply_markup=cancel_kb(uid), parse_mode="Markdown")
            set_state(uid, "admin_task_add_name", {"category": text})
            return
        else:
            bot.send_message(uid, t(uid, "admin_invalid"), reply_markup=categories_choice_kb(uid))
            # Stay in "admin_task_add_cat" state
            return

    if state == "admin_task_add_name":
        cat  = data["category"]
        name = text.strip()
        if name in tasks_data.get(cat, {}):
            bot.send_message(uid, t(uid, "admin_task_exists", name=escape_markdown(name)), reply_markup=admin_task_kb(uid), parse_mode="Markdown")
            set_state(uid, "admin_tasks")
            return
        else:
            data["task_name"] = name
            set_state(uid, "admin_task_add_reward", data)
            bot.send_message(uid, t(uid, "admin_enter_reward", task_name=escape_markdown(name)), reply_markup=cancel_kb(uid), parse_mode="Markdown")
            return

    if state == "admin_task_add_reward":
        try:
            reward = round(float(text), 4)
            if reward <= 0:
                raise ValueError
        except ValueError:
            bot.send_message(uid, t(uid, "admin_invalid_number"), reply_markup=cancel_kb(uid))
            return

        data["reward"] = reward
        set_state(uid, "admin_task_add_ptime", data)
        bot.send_message(uid, t(uid, "admin_enter_payment_time", task_name=escape_markdown(data["task_name"])), reply_markup=cancel_kb(uid), parse_mode="Markdown")
        return

    if state == "admin_task_add_ptime":
        try:
            ptime = int(text)
            if ptime <= 0:
                raise ValueError
        except ValueError:
            bot.send_message(uid, t(uid, "admin_invalid_number"), reply_markup=cancel_kb(uid))
            return

        data["payment_time_hours"] = ptime
        set_state(uid, "admin_task_add_instructions", data)
        bot.send_message(uid, t(uid, "admin_enter_instructions", task_name=escape_markdown(data["task_name"])), reply_markup=cancel_kb(uid), parse_mode="Markdown")
        return

    if state == "admin_task_add_instructions":
        data["instructions"] = text
        set_state(uid, "admin_task_add_fields_count", data)
        bot.send_message(uid, t(uid, "admin_enter_fields_count", task_name=escape_markdown(data["task_name"])), reply_markup=cancel_kb(uid), parse_mode="Markdown")
        return

    if state == "admin_task_add_fields_count":
        try:
            count = int(text)
            if count < 0:
                raise ValueError
        except ValueError:
            bot.send_message(uid, t(uid, "admin_invalid_number"), reply_markup=cancel_kb(uid))
            return

        if count == 0:
            _finalize_task(uid, data, [])
            return
        else:
            data["fields_count"] = count
            data["fields"] = []
            data["field_idx"] = 1
            set_state(uid, "admin_task_add_field_name", data)
            bot.send_message(uid, t(uid, "admin_enter_field_name", num=1), reply_markup=cancel_kb(uid))
            return

    if state == "admin_task_add_field_name":
        fields    = data.get("fields", [])
        idx       = data.get("field_idx", 1)
        count     = data.get("fields_count", 1)

        fields.append(text.strip())
        if idx >= count:
            _finalize_task(uid, data, fields)
            return
        else:
            data["fields"] = fields
            data["field_idx"] = idx + 1
            set_state(uid, "admin_task_add_field_name", data)
            bot.send_message(uid, t(uid, "admin_enter_field_name", num=idx + 1), reply_markup=cancel_kb(uid))
            return

    if state == "admin_task_del_cat":
        if text in tasks_data:
            tasks = tasks_data[text]
            if not tasks:
                bot.send_message(uid, t(uid, "admin_no_tasks_del"), reply_markup=admin_task_kb(uid))
                set_state(uid, "admin_tasks")
            else:
                kb = ReplyKeyboardMarkup(resize_keyboard=True)
                for tname in tasks:
                    kb.add(KeyboardButton(tname))
                kb.add(KeyboardButton(t(uid, "cancel_btn")))
                bot.send_message(uid, t(uid, "admin_select_task_del"), reply_markup=kb)
                set_state(uid, "admin_task_del_task", {"category": text})
            return
        else:
            bot.send_message(uid, t(uid, "admin_invalid"), reply_markup=categories_choice_kb(uid))
            # Stay in "admin_task_del_cat" state
            return

    if state == "admin_task_del_task":
        cat = data["category"]
        if text in tasks_data.get(cat, {}):
            del tasks_data[cat][text]
            if not tasks_data[cat]:
                del tasks_data[cat]
            save_data()
            bot.send_message(uid, t(uid, "admin_task_deleted", name=escape_markdown(text)), reply_markup=admin_task_kb(uid), parse_mode="Markdown")
            set_state(uid, "admin_tasks")
            return
        else:
            bot.send_message(uid, t(uid, "admin_invalid"), reply_markup=admin_task_kb(uid))
            # Stay in "admin_task_del_task" state
            return

    # --- Admin submissions ---
    if state == "admin_sub_list":
        # Using regex to parse button text which might contain dynamic parts
        approve_pattern = re.compile(f"^{re.escape(t(uid, 'admin_approve_btn', idx='').replace('#', ''))}(\\d+)$")
        reject_pattern  = re.compile(f"^{re.escape(t(uid, 'admin_reject_btn', idx='').replace('#', ''))}(\\d+)$")

        match_approve = approve_pattern.match(text)
        match_reject  = reject_pattern.match(text)

        action = None
        idx = -1

        if match_approve:
            action = "approve"
            idx = int(match_approve.group(1))
        elif match_reject:
            action = "reject"
            idx = int(match_reject.group(1))

        if action and 0 <= idx < len(pending_submissions):
            sub = pending_submissions[idx]
            
            if sub["status"] != "pending":
                bot.send_message(uid, t(uid, "admin_already_processed"), reply_markup=admin_main_kb(uid))
                set_state(uid, "admin_main")
                return

            data_str = "\n".join(f"• {escape_markdown(k)}: `{escape_markdown(str(v))}`" for k, v in sub["submitted_data"].items()) or "—"
            _, task_info = find_task(sub["task_name"])
            ptime = sub.get("payment_time_hours") or (task_info["payment_time_hours"] if task_info else 24)

            bot.send_message(uid,
                t(uid, "admin_sub_detail",
                  idx=idx,
                  submission_id=sub["submission_id"],
                  user_id=sub["user_id"],
                  task_name=escape_markdown(sub["task_name"]),
                  reward=sub["reward"],
                  payment_time=ptime,
                  submitted_at=fmt_dt(sub["submitted_at"]),
                  data_str=data_str),
                parse_mode="Markdown")

            if action == "approve":
                sub["status"] = "approved"
                due = datetime.datetime.now() + datetime.timedelta(hours=ptime)
                sub["payment_due_at"] = due.isoformat()
                save_data()
                bot.send_message(uid, t(uid, "admin_approved_ok", payment_time=ptime),
                                 reply_markup=admin_main_kb(uid), parse_mode="Markdown")
                set_state(uid, "admin_main")
                safe_send(sub["user_id"],
                    t(sub["user_id"], "task_approved_notif",
                      task_name=escape_markdown(sub["task_name"]),
                      reward=sub["reward"],
                      payment_due_at=fmt_dt(sub["payment_due_at"])),
                    parse_mode="Markdown")
            else: # reject action
                sub["status"] = "rejected"
                save_data()
                bot.send_message(uid, t(uid, "admin_rejected_ok"), reply_markup=admin_main_kb(uid))
                set_state(uid, "admin_main")
                submitted = sub.get("submitted_data", {})
                username_val = next(iter(submitted.values()), "Unknown") if submitted else "Unknown"
                safe_send(sub["user_id"],
                    t(sub["user_id"], "task_rejected_notif", username=escape_markdown(username_val)),
                    parse_mode="Markdown")
            return
        else:
            bot.send_message(uid, t(uid, "admin_invalid"), reply_markup=admin_main_kb(uid))
            set_state(uid, "admin_main")
            return

    # --- Admin withdrawals ---
    if state == "admin_wd_list":
        # Using regex to parse button text which might contain dynamic parts
        approve_pattern = re.compile(f"^{re.escape(t(uid, 'admin_wd_approve_btn', idx='').replace('WD#', ''))}(\\d+)$")
        reject_pattern  = re.compile(f"^{re.escape(t(uid, 'admin_wd_reject_btn', idx='').replace('WD#', ''))}(\\d+)$")

        match_approve = approve_pattern.match(text)
        match_reject  = reject_pattern.match(text)

        action = None
        idx = -1

        if match_approve:
            action = "approve"
            idx = int(match_approve.group(1))
        elif match_reject:
            action = "reject"
            idx = int(match_reject.group(1))

        if action and 0 <= idx < len(withdraw_requests):
            req = withdraw_requests[idx]

            if req["status"] != "pending":
                bot.send_message(uid, t(uid, "withdraw_already_processed"), reply_markup=admin_main_kb(uid))
                set_state(uid, "admin_main")
                return
            
            bot.send_message(uid,
                t(uid, "admin_wd_detail",
                  idx=idx,
                  user_id=req["user_id"],
                  amount=req["amount"],
                  method=req["method"],
                  account=escape_markdown(req["account"]),
                  status=req["status"]),
                parse_mode="Markdown")

            if action == "approve":
                bot.send_message(uid, t(uid, "admin_enter_txn_id"), reply_markup=cancel_kb(uid))
                set_state(uid, "admin_wd_txn_input", {"wd_idx": idx})
            else:
                req["status"] = "rejected"
                add_balance(req["user_id"], req["amount"])  # refund
                save_data()
                bot.send_message(uid, t(uid, "admin_wd_rejected_ok"), reply_markup=admin_main_kb(uid))
                set_state(uid, "admin_main")
                safe_send(req["user_id"],
                    t(req["user_id"], "withdraw_rejected_notif", amount=req["amount"]),
                    parse_mode="Markdown")
            return
        else:
            bot.send_message(uid, t(uid, "admin_invalid"), reply_markup=admin_main_kb(uid))
            set_state(uid, "admin_main")
            return

    if state == "admin_wd_txn_input":
        idx = data["wd_idx"]
        req = withdraw_requests[idx]
        txn = text.strip() if text.strip() not in ("", "-") else "N/A"
        
        fee, receive = calc_fee(req["method"], req["amount"]) 

        req["status"]         = "approved"
        req["transaction_id"] = txn
        save_data()
        bot.send_message(uid, t(uid, "admin_wd_approved_ok"), reply_markup=admin_main_kb(uid))
        set_state(uid, "admin_main")
        safe_send(req["user_id"],
            t(req["user_id"], "withdraw_approved_notif",
              method=req["method"],
              receive_amount=receive,
              transaction_id=escape_markdown(txn)),
            parse_mode="Markdown")
        return

    # --- Admin users ---
    if state == "admin_user_list":
        # Remove markdown backticks for user ID
        uid_target = text.strip().lstrip("`").rstrip("`")
        if uid_target in user_profiles or uid_target in user_balance:
            profile = user_profiles.get(uid_target, {})
            sub_count = sum(1 for s in pending_submissions if str(s["user_id"]) == uid_target) 
            bot.send_message(uid,
                t(uid, "admin_user_detail",
                  user_id=uid_target,
                  name=escape_markdown(profile.get("name", "Unknown")),
                  bal=get_balance(uid_target),
                  sub_count=sub_count,
                  joined=fmt_dt(profile.get("joined_at", ""))),
                reply_markup=user_action_kb(uid),
                parse_mode="Markdown")
            set_state(uid, "admin_user_action", {"target": uid_target})
            return
        else:
            bot.send_message(uid, t(uid, "admin_invalid"), reply_markup=admin_main_kb(uid))
            set_state(uid, "admin_main")
            return

    if state == "admin_user_action":
        target = data["target"]
        if text == t(uid, "admin_set_balance_btn"):
            bot.send_message(uid,
                t(uid, "admin_edit_balance_prompt", user_id=target, bal=get_balance(target)),
                reply_markup=cancel_kb(uid), parse_mode="Markdown")
            set_state(uid, "admin_user_set_bal", {"target": target})
            return
        elif text == t(uid, "admin_add_balance_btn"):
            bot.send_message(uid,
                t(uid, "admin_add_balance_prompt", user_id=target),
                reply_markup=cancel_kb(uid), parse_mode="Markdown")
            set_state(uid, "admin_user_add_bal", {"target": target})
            return
        else:
            bot.send_message(uid, t(uid, "admin_invalid"), reply_markup=admin_main_kb(uid))
            set_state(uid, "admin_main")
            return

    if state == "admin_user_set_bal":
        target = data["target"]
        try:
            new_bal = round(float(text), 4)
            if new_bal < 0:
                raise ValueError
        except ValueError:
            bot.send_message(uid, t(uid, "admin_invalid_number"), reply_markup=cancel_kb(uid))
            return

        set_balance(target, new_bal)
        bot.send_message(uid, t(uid, "admin_balance_updated", bal=new_bal), reply_markup=admin_main_kb(uid), parse_mode="Markdown")
        set_state(uid, "admin_main")
        return

    if state == "admin_user_add_bal":
        target = data["target"]
        try:
            amount = round(float(text), 4)
            if amount <= 0:
                raise ValueError
        except ValueError:
            bot.send_message(uid, t(uid, "admin_invalid_number"), reply_markup=cancel_kb(uid))
            return

        add_balance(target, amount)
        bot.send_message(uid,
            t(uid, "admin_balance_added", amount=amount, bal=get_balance(target)),
            reply_markup=admin_main_kb(uid), parse_mode="Markdown")
        set_state(uid, "admin_main")
        return

    # --- Withdrawal settings ---
    if state == "admin_wd_settings":
        if text in withdraw_settings:
            set_state(uid, "admin_wd_settings_edit_min", {"method": text})
            bot.send_message(uid, t(uid, "admin_enter_min", method=escape_markdown(text)), reply_markup=cancel_kb(uid), parse_mode="Markdown")
            return
        else:
            bot.send_message(uid, t(uid, "admin_invalid"), reply_markup=admin_wd_settings_kb(uid))
            # Stay in "admin_wd_settings" state
            return

    if state == "admin_wd_settings_edit_min":
        try:
            val = float(text)
            if val < 0:
                raise ValueError
        except ValueError:
            bot.send_message(uid, t(uid, "admin_invalid_number"), reply_markup=cancel_kb(uid))
            return

        data["min"] = val
        bot.send_message(uid, t(uid, "admin_enter_fee", method=escape_markdown(data["method"])), reply_markup=cancel_kb(uid), parse_mode="Markdown")
        set_state(uid, "admin_wd_settings_edit_fee", data)
        return

    if state == "admin_wd_settings_edit_fee":
        try:
            val = float(text)
            if val < 0:
                raise ValueError
        except ValueError:
            bot.send_message(uid, t(uid, "admin_invalid_number"), reply_markup=cancel_kb(uid))
            return

        method = data["method"]
        withdraw_settings[method]["min_amount"] = data["min"]
        withdraw_settings[method]["fee_value"]  = val
        if withdraw_settings[method].get("fee_type") == "percentage":
            withdraw_settings[method]["fee_value"] = min(1.0, max(0.0, val))

        save_data()
        bot.send_message(uid, t(uid, "admin_wd_updated", method=escape_markdown(method)), reply_markup=admin_main_kb(uid), parse_mode="Markdown")
        set_state(uid, "admin_main")
        return

    # Fallback for any truly unhandled state
    send_home(uid, t(uid, "admin_invalid"))


# ============================================================
#  🔍  SHOW HELPERS
# ============================================================
def handle_tasks(uid):
    if not tasks_data:
        bot.send_message(uid, t(uid, "no_categories"), reply_markup=home_kb(uid))
        clear_state(uid)
        return
    bot.send_message(uid, t(uid, "select_category"), reply_markup=cat_kb(uid))
    set_state(uid, "select_category")

def handle_balance(uid):
    bal = get_balance(uid)
    pc  = get_pending_count(uid)
    bot.send_message(uid,
        t(uid, "your_balance", bal=bal, pending_count=pc),
        reply_markup=home_kb(uid),
        parse_mode="Markdown")

def handle_withdraw_start(uid):
    bal = get_balance(uid)
    if not withdraw_settings:
        bot.send_message(uid, "No withdrawal methods configured by admin.", reply_markup=home_kb(uid))
        clear_state(uid)
        return
    if bal <= 0:
        bot.send_message(uid, t(uid, "withdraw_low_balance", bal=bal), reply_markup=home_kb(uid))
        clear_state(uid)
        return
    bot.send_message(uid, t(uid, "withdraw_method"), reply_markup=method_kb(uid))
    set_state(uid, "withdraw_method")

def show_admin_submissions(uid):
    pending = [(i, s) for i, s in enumerate(pending_submissions) if s["status"] == "pending"]
    if not pending:
        bot.send_message(uid, t(uid, "admin_no_submissions"), reply_markup=admin_main_kb(uid))
        set_state(uid, "admin_main")
        return
    
    pending.sort(key=lambda x: x[1].get("submitted_at", "z"))

    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    lines = []
    for i, s in pending:
        lines.append(t(uid, "admin_sub_line", idx=i, task_name=escape_markdown(s["task_name"]), user_id=s["user_id"], reward=s["reward"]))
        kb.row(
            KeyboardButton(t(uid, "admin_approve_btn", idx=i)),
            KeyboardButton(t(uid, "admin_reject_btn",  idx=i))
        )
    kb.add(KeyboardButton(t(uid, "cancel_btn")))
    msg = t(uid, "admin_submissions_title", count=len(pending)) + "\n\n" + "\n".join(lines)
    bot.send_message(uid, msg, reply_markup=kb, parse_mode="Markdown")
    set_state(uid, "admin_sub_list")

def show_admin_withdrawals(uid):
    pending = [(i, r) for i, r in enumerate(withdraw_requests) if r["status"] == "pending"]
    if not pending:
        bot.send_message(uid, t(uid, "admin_no_withdrawals"), reply_markup=admin_main_kb(uid))
        set_state(uid, "admin_main")
        return

    pending.sort(key=lambda x: x[1].get("request_time", "z"))

    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    lines = []
    for i, r in pending:
        lines.append(t(uid, "admin_wd_line", idx=i, method=r["method"], amount=r["amount"], user_id=r["user_id"]))
        kb.row(
            KeyboardButton(t(uid, "admin_wd_approve_btn", idx=i)),
            KeyboardButton(t(uid, "admin_wd_reject_btn",  idx=i))
        )
    kb.add(KeyboardButton(t(uid, "cancel_btn")))
    msg = t(uid, "admin_withdrawals_title", count=len(pending)) + "\n\n" + "\n".join(lines)
    bot.send_message(uid, msg, reply_markup=kb, parse_mode="Markdown")
    set_state(uid, "admin_wd_list")

def show_admin_users(uid):
    if not user_balance:
        bot.send_message(uid, t(uid, "admin_no_users"), reply_markup=admin_main_kb(uid))
        set_state(uid, "admin_main")
        return
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    lines = []
    sorted_users = sorted(user_balance.items(), key=lambda item: float(item[1]), reverse=True)

    for uid_str, bal in sorted_users:
        profile = user_profiles.get(uid_str, {})
        name    = profile.get("name", "Unknown")
        lines.append(t(uid, "admin_user_line", user_id=uid_str, bal=float(bal), name=escape_markdown(name)))
        kb.add(KeyboardButton(f"`{uid_str}`"))
    kb.add(KeyboardButton(t(uid, "cancel_btn")))
    msg = t(uid, "admin_users_title", count=len(user_balance)) + "\n\n" + "\n".join(lines)
    bot.send_message(uid, msg, reply_markup=kb, parse_mode="Markdown")
    set_state(uid, "admin_user_list")

def show_wd_settings(uid):
    items = []
    for m, s in withdraw_settings.items():
        items.append(t(uid, "admin_wd_setting_item", method=m, min=s["min_amount"], fee=fee_display(m)))
    settings_str = "\n".join(items)
    bot.send_message(uid,
        t(uid, "admin_wd_settings_title", settings=settings_str),
        reply_markup=admin_wd_settings_kb(uid),
        parse_mode="Markdown")
    set_state(uid, "admin_wd_settings")

def _finalize_task(uid, data, fields):
    cat       = data["category"]
    task_name = data["task_name"]
    reward    = data["reward"]
    ptime     = data["payment_time_hours"]
    instr     = data["instructions"]
    tasks_data.setdefault(cat, {})[task_name] = {
        "instructions":       instr,
        "submission_fields":  fields,
        "reward":             reward,
        "payment_time_hours": ptime
    }
    save_data()
    bot.send_message(uid,
        t(uid, "admin_task_added", task_name=escape_markdown(task_name), reward=reward),
        reply_markup=admin_task_kb(uid),
        parse_mode="Markdown")
    set_state(uid, "admin_tasks")


# ============================================================
#  🚀  MAIN
# ============================================================
if __name__ == "__main__":
    load_data()

    # Background threads
    threading.Thread(target=periodic_save,   daemon=True).start()
    threading.Thread(target=payment_checker, daemon=True).start()

    print("✅ PafiyebejjeBot is running...")
    bot.infinity_polling(timeout=30, long_polling_timeout=30)