"""Cửa sổ LAN Chat. Tk chạy trên luồng chính, thao tác mạng chạy ở luồng nền."""
import ctypes

import queue
import sqlite3
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog
from threading import Thread

WHITE = "#ffffff"
PAPER = "#eef2f9"
INK = "#16243a"
MUTED = "#53657b"
BLUE = "#2563eb"
LINE = "#dce5f2"
FIELD = "#f8faff"
GREEN = "#087b46"
TINT = "#e6f0ff"
AWAY = "#8b540c"


def label(parent, text="", size=11, bold=False, color=INK):
    return tk.Label(parent, text=text, bg=WHITE, fg=color, anchor="w",
                    font=("Segoe UI", size, "bold" if bold else "normal"))


def rounded(canvas, x, y, right, bottom, radius, fill, outline=""):
    r = min(1.8*radius, (right-x)/2, (bottom-y)/2)
    points = (x+r,y, right-r,y, right,y,right,y+r, right,bottom-r,right,bottom,
              right-r,bottom,x+r,bottom,x,bottom,x,bottom-r,x,y+r,x,y)
    return canvas.create_polygon(points, smooth=True, splinesteps=24, fill=fill, outline=outline)


def field(parent, hint, variable=None):
    box = tk.Canvas(parent, height=46, width=80, bg=WHITE, highlightthickness=0)
    variable = variable if variable is not None else tk.StringVar(box)
    entry = tk.Entry(box, textvariable=variable, relief="flat", bd=0, bg=FIELD,
                     fg=INK, insertbackground=INK, font=("Segoe UI",12))
    entry.place(x=35, rely=.5, anchor="w", relwidth=1, width=-49)
    ghost = tk.Label(box, text=hint, bg=FIELD, fg=MUTED, font=("Segoe UI",12), cursor="xterm")
    def draw(_=None):
        box.delete("all")
        focused = box.focus_get() == entry
        rounded(box,1,1,box.winfo_width()-1,box.winfo_height()-1,14,FIELD,BLUE if focused else LINE)
        box.create_text(17,23,text="›",fill=BLUE,font=("Segoe UI",14,"bold"))
        if variable.get():
            ghost.place_forget()
        else:
            ghost.place(x=39,rely=.5,anchor="w")
    for event in ("<FocusIn>","<FocusOut>"):
        entry.bind(event,draw)
    for widget in (box,ghost):
        widget.bind("<Button-1>",lambda _:entry.focus_set())
    box.bind("<Configure>",draw)
    variable.trace_add("write",lambda *_:draw())
    return box,entry


ASSETS = Path(__file__).with_name("assets")


class Desktop:
    def __init__(self, root, chat, args, events):
        self.root, self.chat, self.events = root, chat, events
        self.commands = queue.Queue()
        self.room, self.last_id = None, 0
        self.files, self.cards = {}, {}
        self.help_open = False
        root.title(f"LAN Chat · {chat.name}")
        root.geometry("1200x760")
        root.minsize(780, 500)
        root.configure(bg=PAPER)
        root.protocol("WM_DELETE_WINDOW", self.close)

        shell = tk.Frame(root,bg=LINE,padx=1,pady=1)
        shell.pack(fill="both",expand=True,padx=22,pady=18)
        caption = label(shell,f"LAN Chat · {chat.name}",10,True,MUTED)
        caption.configure(bg=PAPER,padx=16,pady=8)
        caption.pack(fill="x")
        side = tk.Frame(shell, bg=FIELD, width=300)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        def heading(parent, value, size=11, bold=False, color=INK):
            widget = label(parent, value, size, bold, color)
            widget.configure(bg=parent["bg"])
            widget.pack(anchor="w", padx=20, pady=4)
            return widget
        brand = tk.Frame(side,bg=FIELD)
        brand.pack(fill="x",padx=20,pady=(22,0))
        tile = tk.Canvas(brand,width=44,height=44,bg=FIELD,highlightthickness=0)
        tile.pack(side="left",padx=(0,10))
        rounded(tile,1,1,43,43,12,BLUE)
        rounded(tile,11,13,33,29,5,BLUE,WHITE)
        tile.create_line(15,28,15,32,21,28,fill=WHITE,width=1.5)
        for x in (17,22,27):
            tile.create_oval(x-1,20,x+1,22,fill=WHITE,outline="")
        label(brand,"LAN Chat",19,True).pack(side="left")
        brand.winfo_children()[-1].configure(bg=FIELD)
        heading(side, "Nhắn tin trong mạng nội bộ", color=MUTED)
        heading(side, "Người dùng trong LAN", 12, True).pack_configure(pady=(28,6))
        self.list_note = heading(side, "", color=MUTED)
        self.list_note.pack_forget()
        self.list_empty = tk.Canvas(side,width=258,height=78,bg=FIELD,highlightthickness=0)
        self.list_empty.pack(pady=(40,8))
        border = rounded(self.list_empty,1,1,257,77,13,PAPER,LINE)
        self.list_empty.itemconfigure(border,dash=(4,3))
        self.list_empty.create_text(16,25,anchor="w",text="Danh sách chưa hiển thị",fill=INK,
                                    font=("Segoe UI",11,"bold"))
        self.list_empty.create_text(16,49,anchor="w",text="Nhập /list rồi nhấn Enter.",fill=MUTED,
                                    font=("Segoe UI",10))
        account = tk.Frame(side,bg=FIELD)
        account.pack(side="bottom",fill="x")
        tk.Frame(account,bg=LINE,height=1).pack(fill="x",pady=(0,10))
        avatar = tk.Canvas(account,width=36,height=36,bg=FIELD,highlightthickness=0)
        avatar.place(x=20,y=22)
        avatar.create_oval(0,0,36,36,fill=TINT,outline="")
        avatar.create_text(18,18,text=chat.name[0].upper(),fill=BLUE,font=("Segoe UI",11,"bold"))
        heading(account,f"{chat.name} (bạn)",11,True).pack_configure(padx=66)
        self.profile = heading(account,"",10,True,GREEN)
        self.profile.pack_configure(padx=66)
        heading(account,"/status online · /status away\n/quit để thoát ứng dụng",9,color=MUTED).pack_configure(pady=(10,15))
        self.people = tk.Text(side, bg=FIELD, fg=INK, font=("Segoe UI",11), bd=0,
                              highlightthickness=0, takefocus=0, state="disabled", wrap="word")
        self.people.pack(fill="both", expand=True, padx=20, pady=8)
        self.peer_cards = []
        self.message_day = None

        pane = tk.Frame(shell,bg=WHITE)
        pane.pack(side="left", fill="both", expand=True, padx=(1,0))
        header = tk.Frame(pane,bg=WHITE)
        header.pack(fill="x",padx=22,pady=14)
        self.header_hints = label(header,"/help để xem các lệnh",10,color=MUTED)
        self.header_hints.pack(side="right")
        self.chat_avatar = tk.Canvas(header,width=44,height=44,bg=WHITE,highlightthickness=0)
        self.chat_avatar.create_oval(0,0,44,44,fill=TINT,outline="")
        self.avatar_letter = self.chat_avatar.create_text(22,22,fill=BLUE,font=("Segoe UI",13,"bold"))
        header_text = tk.Frame(header,bg=WHITE)
        header_text.pack(side="left",fill="x",expand=True)
        self.title = label(header_text,"Cuộc trò chuyện",17,True)
        self.title.pack(fill="x")
        self.connection = label(header_text,"●  Chưa kết nối",10,True,MUTED)
        self.connection.pack(fill="x",pady=(4,0))
        tk.Frame(pane,height=1,bg=LINE).pack(fill="x")
        footer = tk.Frame(pane,bg=WHITE)
        footer.pack(side="bottom",fill="x",padx=20,pady=12)
        tk.Frame(footer,height=1,bg=LINE).pack(fill="x",pady=(0,8))
        prompt = tk.Frame(footer,bg=WHITE)
        prompt.pack(fill="x")
        label(prompt,"Dòng nhập",11,True).pack(side="left")
        label(prompt,"Gõ tin nhắn hoặc lệnh bắt đầu bằng /",10,color=MUTED).pack(side="left",padx=12)
        box,self.entry = field(footer,"Gõ /list để bắt đầu…")
        box.pack(fill="x",pady=5)
        label(footer,"Enter để gửi hoặc chạy lệnh     ·     /help để xem các lệnh",10,color=MUTED).pack(anchor="w")
        self.entry.bind("<Return>",self.submit)
        self.entry.bind("<KP_Enter>",self.submit)

        self.notice = tk.Text(pane,height=3, bg=FIELD,fg=MUTED,font=("Segoe UI",10),
                              relief="flat",padx=12,pady=5,takefocus=0, state="disabled",wrap="word")
        self.notice.pack(side="bottom",fill="x",padx=20)
        body = tk.Frame(pane,bg=WHITE)
        body.pack(fill="both",expand=True,padx=20,pady=12)
        self.history = tk.Text(body,bg=WHITE,fg=INK,bd=0,highlightthickness=0,
                               takefocus=0,state="disabled",wrap="word",font=("Segoe UI",12))
        self.history.pack(fill="both",expand=True)
        self.empty = tk.Frame(body,bg=WHITE)
        emblem = tk.Canvas(self.empty,width=66,height=66,bg=WHITE,highlightthickness=0)
        emblem.pack(pady=(0,12))
        emblem.create_oval(0,0,66,66,fill=TINT,outline="")
        rounded(emblem,15,22,51,43,5,TINT,BLUE)
        emblem.create_line(20,42,20,49,29,42,fill=BLUE,width=2)
        for x in (25,33,41):
            emblem.create_oval(x-1,31,x+1,33,fill=BLUE,outline="")
        label(self.empty,"Chưa có cuộc trò chuyện",16,True).pack()
        self.empty_hint = label(self.empty,"Gõ /list để xem người dùng trong LAN.",11,color=MUTED)
        self.empty_hint.pack(pady=(7,2))
        label(self.empty,"Gõ /chat với tên hoặc số thứ tự để kết nối.",11,color=MUTED).pack()
        self.empty.place(relx=.5,rely=.5,anchor="center")
        for key, widget in (("",self.history),("Control-",self.people),("Shift-",self.notice)):
            for event,delta in (("Prior",-1),("Next",1)):
                self.entry.bind(f"<{key}{event}>",lambda _,w=widget,d=delta: w.yview_scroll(d,"pages") or "break")
        self.history.tag_configure("own",justify="right",spacing1=4,spacing3=4)
        self.history.tag_configure("peer",spacing1=4,spacing3=4)
        self.history.tag_configure("date",justify="center",foreground=MUTED,spacing1=12,spacing3=12)
        self.history.tag_configure("time",foreground=MUTED,font=("Segoe UI",9))
        self.history.tag_configure("date", justify="center", foreground=MUTED, spacing3=12)
        self.history.tag_configure("time", foreground=MUTED, font=("Segoe UI", 9))
        self.history.tag_configure("help",foreground=MUTED,background=FIELD,lmargin1=14,
                                   lmargin2=14,rmargin=14,spacing1=7,spacing3=7,tabs=(220,))
        self.history.tag_configure("help_heading",font=("Segoe UI",16,"bold"),foreground=INK)
        self.history.tag_configure("help_command",font=("Segoe UI",11,"bold"),foreground=BLUE)
        chat.on_progress = lambda *data: events.put(("file",data))
        Thread(target=self.work,daemon=True).start()
        root.after_idle(self.entry.focus_force)

    def work(self):
        while True:
            line = self.commands.get()
            if line is None:
                return
            try:
                if line.strip().lower() != "/help":
                    self.events.put(("resume",None))
                result = self.chat.command(line)
                if isinstance(result,list):
                    self.events.put(("list",result))
            except (ValueError,OSError,sqlite3.Error) as exc:
                self.events.put(f"[!] {exc}")
            if self.chat.stopped.is_set():
                return

    def submit(self,_=None):
        line = self.entry.get()
        self.entry.delete(0,"end")
        self.commands.put(line)
        return "break"

    def lines(self):
        self.tick()
        self.root.mainloop()
        return ()

    def close(self):
        self.chat.stopped.set()
        self.chat.changed.set()
        self.commands.put(None)
        self.root.quit()

    def show_list(self, rows):
        self.list_empty.pack_forget()
        self.list_note.configure(text=f"Kết quả /list · {len(rows)} người dùng"+
                                 ("\nGõ /chat <tên> hoặc /chat <số>." if rows else ""),justify="left")
        self.list_note.pack(before=self.people,anchor="w",padx=20,pady=4)
        self.empty_hint.configure(text="Danh sách LAN đã hiển thị ở cột trái.")
        self.people.configure(state="normal")
        self.people.delete("1.0","end")
        self.peer_cards.clear()
        for i,(name,ip,status) in enumerate(rows,1):
            tile = tk.Canvas(self.people,width=258,height=68,bg=FIELD,highlightthickness=0)
            background = rounded(tile,1,1,257,67,13,WHITE,LINE)
            tile.create_oval(10,18,38,46,fill=TINT,outline="")
            tile.create_text(24,32,text=name[0].upper(),fill=BLUE,font=("Segoe UI",10,"bold"))
            short_name = name if len(name)<=22 else name[:21]+"…"
            tile.create_text(48,19,anchor="w",text=f"{i}. {short_name}",fill=INK,font=("Segoe UI",11,"bold"))
            tile.create_text(48,43,anchor="w",text=ip,fill=MUTED,font=("Segoe UI",9))
            online = status=="online"
            color = GREEN if online else AWAY
            tile.create_oval(145,40,151,46,fill=color,outline="")
            tile.create_text(157,43,anchor="w",text="Trực tuyến" if online else "Vắng mặt",
                             fill=color,font=("Segoe UI",9,"bold"))
            self.people.window_create("end",window=tile,pady=4)
            self.people.insert("end","\n")
            self.peer_cards.append((tile,background,name))
        self.people.configure(state="disabled")

    def clear(self):
        self.history.delete("1.0","end")
        self.cards.clear()
        self.last_id = 0
        self.message_day = None
        self.help_open = False

    def bubble(self, body, tag, title="", file=False):
        tile = tk.Canvas(self.history,bg=WHITE,highlightthickness=0)
        fill = TINT if tag=="own" else PAPER
        x = 42 if file else 14
        limit = max(170,min(360,self.history.winfo_width()-95))
        y = 10
        if title:
            item = tile.create_text(x,y,anchor="nw",text=title,width=limit,fill=INK,
                                    font=("Segoe UI",10,"bold"))
            y = tile.bbox(item)[3]+4
        item = tile.create_text(x,y,anchor="nw",text=body,width=limit,
                                fill=MUTED if title else INK,font=("Segoe UI",10))
        if file:
            tile.create_oval(10,11,34,35,fill=TINT,outline="")
            tile.create_polygon(18,16,24,16,28,20,28,30,18,30,fill="#3969ac")
        bounds = tile.bbox("all")
        width = max(bounds[2]+14,235 if file else 0)
        height = max(bounds[3]+10,46 if file else 36)
        tile.configure(width=width,height=height)
        tile.tag_lower(rounded(tile,1,1,width-1,height-1,12,fill,LINE if title else ""))
        self.history.window_create("end",window=tile)
        self.history.insert("end","\n",tag)
        self.history.tag_add(tag,"end-2c linestart","end-1c")
        return tile,item

    def card(self, token):
        peer,filename,action,value = self.files[token]
        if not self.room or peer not in self.room[1:] or self.help_open:
            return
        if value=="100%":
            status = "Đã gửi tệp" if action=="Gửi" else "Đã lưu vào downloads"
        elif value.endswith("%"):
            status = "Đang gửi tệp qua TCP" if action=="Gửi" else "Đang nhận tệp qua TCP"
        else:
            status = "Gửi tệp thất bại" if action=="Gửi" else "Nhận tệp thất bại"
        if token not in self.cards:
            side = "own" if action=="Gửi" else "peer"
            self.cards[token] = self.bubble(status,side,filename,file=True)
        else:
            tile,item = self.cards[token]
            tile.itemconfigure(item,text=status)
        if not value.endswith("%"):
            self.system(value)

    def tick(self):
        if self.chat.stopped.is_set():
            self.close()
            return
        with self.chat.lock:
            name, group = self.chat.partner, sorted(self.chat.group)
            room = ["dm",name] if name else (["group",*sorted([self.chat.name,*group])] if group else None)
            addr = self.chat.peers.get(name)
            status = self.chat.status
        self.profile.configure(text="●  Trực tuyến" if status=="online" else "●  Vắng mặt",
                               fg=GREEN if status=="online" else AWAY)
        if room != self.room:
            if room:
                self.chat_avatar.itemconfigure(self.avatar_letter,text=name[0].upper() if name else "N")
                self.chat_avatar.pack(side="left",before=self.title.master,padx=(0,12))
            else:
                self.chat_avatar.pack_forget()
        self.header_hints.configure(text="/help  ·  /leave" if room else "/help để xem các lệnh")
        self.title.configure(text=name or (", ".join(group) if group else "Cuộc trò chuyện"))
        self.connection.configure(text=((addr[0][0]+"    " if addr else "")+"●  Đã kết nối TCP") if room else "●  Chưa kết nối",fg=GREEN if room else MUTED)
        self.history.configure(state="normal")
        at_end = self.history.yview()[1] >= .99
        if self.room != room:
            self.room = room
            self.clear()
            for token in self.files:
                self.card(token)
            at_end = True
        while not self.events.empty():
            event = self.events.get_nowait()
            if isinstance(event,tuple):
                kind,data = event
                if kind=="list":
                    self.show_list(data)
                elif kind=="file":
                    token,*details = data
                    self.files[token] = details
                    self.card(token)
                    if not room or details[0] not in room[1:]:
                        if details[-1] in ("0%","100%") or not details[-1].endswith("%"):
                            self.system(f"{details[2]} tệp · {details[1]} · {details[0]}")
                elif kind=="resume":
                    if self.help_open:
                        self.clear()
                        for token in self.files:
                            self.card(token)
            elif event.startswith("Lệnh LAN Chat"):
                self.clear()
                self.help_open = True
                self.history.insert("end","Trợ giúp · /help\n",("help","help_heading"))
                self.history.insert("end","Nhập lệnh ở ô bên dưới rồi nhấn Enter.\n","help")
                for row in event.splitlines()[1:]:
                    command, description = row.strip().rsplit("  ", 1)
                    self.history.insert("end",command.rstrip(),("help","help_command"))
                    self.history.insert("end","\t"+description.strip()+"\n","help")
            elif event.startswith(("[*]","[!]")) or not event.startswith(("[","  ")):
                self.system(event)
                if room and not self.help_open and event.startswith("[*] Tin mới từ "):
                    self.bubble("Dùng /chat <tên> để mở hội thoại.", "peer", event[4:])
        for tile,background,peer in self.peer_cards:
            fill = TINT if peer==name or peer in group else WHITE
            if tile.itemcget(background,"fill") != fill:
                tile.itemconfigure(background,fill=fill)
        if room and not self.help_open:
            try:
                for row in self.chat.history(room,self.last_id):
                    tag = "own" if row["sender"]==self.chat.name else "peer"
                    body = row["body"]
                    if row["token"]:
                        body = f"Tệp · {body}    /download {row['id']}"
                    local = time.localtime(row["created"])
                    day = time.strftime("%d/%m/%Y", local)
                    if day != self.message_day:
                        caption = "Hôm nay" if day == time.strftime("%d/%m/%Y") else day
                        self.history.insert("end", caption + "\n", "date")
                        self.message_day = day
                    title = row["sender"] if room[0] == "group" else ""
                    self.bubble(body, tag, title)
                    self.history.insert("end", time.strftime("%H:%M", local) + "\n", (tag, "time"))
                    self.last_id = row["id"]
            except sqlite3.Error as exc:
                self.system(f"Lỗi lịch sử: {exc}")
        self.history.configure(state="disabled")
        if room or self.help_open:
            self.empty.place_forget()
        else:
            self.empty.place(relx=.5,rely=.5,anchor="center")
        if at_end:
            self.history.see("end")
        self.root.after(100,self.tick)

    def system(self,line):
        self.notice.configure(state="normal")
        self.notice.insert("end",line+"\n")
        self.notice.see("end")
        self.notice.configure(state="disabled")


def launch(args, chat_class):
    if hasattr(ctypes,"windll"):
        ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    root.iconphoto(True,tk.PhotoImage(file=str(ASSETS/"icon-nhan-tin.png"),master=root))
    root.withdraw()
    root.title("LAN Chat")
    try:
        name = args.name
        while not name or not name.strip() or not name.strip().isprintable() or "|" in name:
            name = simpledialog.askstring("LAN Chat","Tên hiển thị trong mạng LAN",parent=root)
            if name is None:
                return
            if not name.strip() or not name.strip().isprintable() or "|" in name:
                messagebox.showerror("Tên chưa hợp lệ","Nhập tên có nội dung, không chứa dấu | hoặc ký tự điều khiển.",parent=root)
        events = queue.Queue()
        chat = chat_class(name.strip(),events.put)
        folder = Path.home()/".lanchat"
        folder.mkdir(exist_ok=True)
        chat.enable_history(folder/"history.sqlite3")
        app = Desktop(root,chat,args,events)
        root.deiconify()
        chat.run(args,app)
    except (OSError,sqlite3.Error) as exc:
        messagebox.showerror("Không thể mở LAN Chat",str(exc),parent=root)
    finally:
        root.destroy()
