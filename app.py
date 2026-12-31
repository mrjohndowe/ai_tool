"""AI Tool standalone desktop application (Python standard library only)."""
import argparse
import threading
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk
from pathlib import Path
from urllib.parse import urlsplit

from core import MODULES, Store, execute, import_csv, render_record
from form_fill import fill_form
from web import start_server

BG, PANEL, EDGE, FG, MUTED, ACCENT = '#10151e', '#1a2330', '#2c394a', '#edf2f7', '#a0aec0', '#58d5bd'


class Workspace(tk.Tk):
    def __init__(self, store):
        super().__init__()
        self.store, self.server, self.selected, self.active = store, None, None, 'overview'
        self.title('AI Tool · Dowe Technologies')
        self.geometry('1230x820')
        self.minsize(900, 650)
        self.configure(bg=BG)
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.option_add('*Font', ('Segoe UI', 11))
        style = ttk.Style(self)
        style.theme_use('clam')
        style.configure('TFrame', background=BG)
        style.configure('TLabel', background=BG, foreground=FG)
        style.configure('TButton', background=EDGE, foreground=FG, padding=9, borderwidth=0)
        style.map('TButton', background=[('active', '#394e64')])
        style.configure('Accent.TButton', background=ACCENT, foreground='#10251f', padding=10)
        style.map('Accent.TButton', background=[('active', '#8be8d6')])
        style.configure('TEntry', fieldbackground=PANEL, foreground=FG, insertcolor=FG, padding=7)
        style.configure('Treeview', background=PANEL, fieldbackground=PANEL, foreground=FG, rowheight=29, borderwidth=0)
        style.configure('Treeview.Heading', background=EDGE, foreground=FG, padding=6)
        style.map('Treeview', background=[('selected', '#34556a')])
        sidebar = tk.Frame(self, bg='#141c27', width=220)
        sidebar.pack(side='left', fill='y'); sidebar.pack_propagate(False)
        tk.Label(sidebar, text='AI Tool', font=('Segoe UI', 26, 'bold'), fg=ACCENT, bg='#141c27').pack(anchor='w', padx=20, pady=(25, 0))
        tk.Label(sidebar, text='Dowe Technologies', fg=MUTED, bg='#141c27').pack(anchor='w', padx=20, pady=(0, 30))
        for kind, label in [('assistant', 'Ask AI'), ('overview', 'Overview')] + [(k,v[0]) for k,v in MODULES.items() if k!='assistant']:
            ttk.Button(sidebar, text=label, command=lambda k=kind:self.navigate(k)).pack(fill='x', padx=14, pady=4)
        ttk.Button(sidebar, text='Open web companion', style='Accent.TButton', command=self.open_web).pack(side='bottom', fill='x', padx=14, pady=18)
        self.main = ttk.Frame(self, padding=24); self.main.pack(side='left', fill='both', expand=True)
        header = ttk.Frame(self.main); header.pack(fill='x')
        self.heading = ttk.Label(header, text='', font=('Segoe UI', 25, 'bold')); self.heading.pack(side='left')
        ttk.Button(header, text='Refresh', command=self.refresh).pack(side='right')
        self.status = ttk.Label(self.main, text='Local SQLite workspace', foreground=ACCENT); self.status.pack(fill='x', pady=(9, 14))
        self.content = ttk.Frame(self.main); self.content.pack(fill='both', expand=True)
        history = ttk.Frame(self.main); history.pack(fill='both', pady=(15,0))
        ttk.Label(history, text='Saved records', font=('Segoe UI', 14, 'bold')).pack(side='top', anchor='w', pady=(0,6))
        self.tree = ttk.Treeview(history, columns=('id','title','module','linked','date'), show='headings', height=6)
        for key, title, width in [('id','ID',60),('title','Title',270),('module','Module',145),('linked','Linked to',80),('date','Created',110)]:
            self.tree.heading(key,text=title);self.tree.column(key,width=width,stretch=key=='title')
        self.tree.pack(fill='both', expand=True); self.tree.bind('<Double-1>', self.choose_record); self.tree.bind('<Return>', self.choose_record)
        self.navigate('assistant')

    def status_text(self, value): self.status.config(text=value)

    def navigate(self, kind):
        self.active, self.selected = kind, None
        for child in self.content.winfo_children(): child.destroy()
        self.heading.config(text='Overview' if kind=='overview' else MODULES[kind][0])
        if kind == 'overview':
            self.stats = ttk.Label(self.content, font=('Segoe UI',15,'bold')); self.stats.pack(anchor='w', pady=(5,25))
            ttk.Label(self.content,text='Linked website',font=('Segoe UI',16,'bold')).pack(anchor='w')
            self.website = ttk.Entry(self.content); self.website.insert(0,self.store.setting('website')); self.website.pack(fill='x',pady=10)
            actions=ttk.Frame(self.content);actions.pack(fill='x')
            ttk.Button(actions,text='Save link',style='Accent.TButton',command=self.save_website).pack(side='left',padx=(0,8))
            ttk.Button(actions,text='Open linked website',command=self.open_website).pack(side='left')
            ttk.Label(self.content,text='The local web companion and desktop share records. External website links are shortcuts.',foreground=MUTED,wraplength=680).pack(anchor='w',pady=(8,25))
            ttk.Label(self.content,text='Gather data from CSV',font=('Segoe UI',16,'bold')).pack(anchor='w')
            ttk.Label(self.content,text='Columns: title, notes, source (optional)',foreground=MUTED).pack(anchor='w',pady=8)
            ttk.Button(self.content,text='Import CSV',command=self.load_csv).pack(anchor='w')
        else:
            self.content.columnconfigure(0,weight=1);self.content.columnconfigure(1,weight=1);self.content.rowconfigure(0,weight=1)
            left=ttk.Frame(self.content);left.grid(row=0,column=0,sticky='nsew',padx=(0,12))
            footer=ttk.Frame(left);footer.pack(side='bottom',fill='x',pady=(8,0))
            scroll_area=ttk.Frame(left);scroll_area.pack(fill='both',expand=True)
            canvas=tk.Canvas(scroll_area,bg=BG,highlightthickness=0);canvas.pack(side='left',fill='both',expand=True)
            scroll=ttk.Scrollbar(scroll_area,orient='vertical',command=canvas.yview);scroll.pack(side='right',fill='y');canvas.configure(yscrollcommand=scroll.set)
            form=ttk.Frame(canvas);window=canvas.create_window((0,0),window=form,anchor='nw')
            form.bind('<Configure>',lambda e:canvas.configure(scrollregion=canvas.bbox('all')))
            canvas.bind('<Configure>',lambda e:canvas.itemconfigure(window,width=e.width))
            self.fields={}
            for key,label,initial in MODULES[kind][1]:
                ttk.Label(form,text=label,foreground=MUTED,wraplength=390).pack(anchor='w',pady=(0,3))
                if key in ('question','notes','items','goal','materials','constraints'):
                    widget=tk.Text(form,height=9 if key=='question' else 3,bg=PANEL,fg=FG,insertbackground=FG,relief='flat',padx=8,pady=6,wrap='word');widget.insert('1.0',initial)
                elif key=='provider':
                    widget=ttk.Combobox(form,values=('Auto','Ollama','OpenAI','Offline'),state='readonly');widget.set(initial)
                elif key=='target':
                    widget=ttk.Combobox(form,values=('Auto',*(v[0] for k,v in MODULES.items() if k!='assistant')),state='readonly');widget.set(initial)
                else:
                    widget=ttk.Entry(form);widget.insert(0,initial)
                widget.pack(fill='x',pady=(0,10));self.fields[key]=widget
            if kind=='assistant':
                ttk.Label(form,text='Try: What is 15% of 240?  •  Compare 120 to 160  •  How do I build a booking website?',foreground=MUTED,wraplength=380).pack(anchor='w',pady=(0,10))
                ttk.Label(form,text='Auto uses offline calculations first, then local Ollama. OpenAI sends the input to the API and may incur charges.',foreground=MUTED,wraplength=380).pack(anchor='w',pady=(0,10))
            self.run_button=ttk.Button(footer,text='Submit / Get answer' if kind=='assistant' else 'Run single local check' if kind=='health' else 'Generate & save',style='Accent.TButton',command=self.run);self.run_button.pack(fill='x',pady=(2,0))
            if kind=='assistant':
                self.fields['question'].bind('<Control-Return>',lambda _event: (self.run_button.invoke(),'break')[1])
                self.fill_button=ttk.Button(footer,text='Fill software form from input',command=self.fill);self.fill_button.pack(fill='x',pady=(6,0))
                ttk.Label(footer,text='Ctrl + Enter to submit',foreground=MUTED).pack(anchor='center',pady=(4,0))
            right=ttk.Frame(self.content);right.grid(row=0,column=1,sticky='nsew')
            result_header=ttk.Frame(right);result_header.pack(fill='x')
            ttk.Label(result_header,text='Result',font=('Segoe UI',15,'bold')).pack(side='left')
            ttk.Button(result_header,text='Export text',command=self.export).pack(side='right')
            self.result=tk.Text(right,bg=PANEL,fg=FG,insertbackground=FG,relief='flat',padx=15,pady=12,wrap='word');self.result.pack(fill='both',expand=True,pady=(8,0));self.result.insert('1.0','Enter a question or data on the left to get an answer.' if kind=='assistant' else 'Your saved result will appear here.');self.result.config(state='disabled')
        self.refresh()

    def refresh(self):
        records=self.store.list()
        if self.active=='overview':
            self.stats.config(text=f'{len(records)} saved records   ·   {sum(r["kind"]=="billing" for r in records)} billing documents   ·   {sum(r["kind"]=="build" for r in records)} build plans')
        self.tree.delete(*self.tree.get_children())
        for record in records:
            if self.active=='overview' or record['kind']==self.active:
                self.tree.insert('', 'end', iid=str(record['id']), values=(record['id'],record['title'],MODULES[record['kind']][0],record['linked_id'] or '—',record['created_at'][:10]))

    def show_record(self,record):
        if self.active!=record['kind']:self.navigate(record['kind'])
        self.selected=record;self.result.config(state='normal');self.result.delete('1.0','end');self.result.insert('1.0',render_record(record));self.result.config(state='disabled')
        self.status_text(f'Saved record #{record["id"]}: {record["title"]}')

    def choose_record(self,_event=None):
        selection=self.tree.selection()
        if selection:self.show_record(self.store.get(int(selection[0])))

    def run(self):
        fields={key:widget.get('1.0','end-1c') if isinstance(widget,tk.Text) else widget.get() for key,widget in self.fields.items()};kind=self.active
        self.run_button.config(state='disabled');self.status_text('Working…')
        def work():
            try:record=execute(self.store,kind,fields);self.after(0,lambda:self.finish(record,None))
            except Exception as exc:self.after(0,lambda error=str(exc):self.finish(None,error))
        threading.Thread(target=work,daemon=True).start()

    def fill(self):
        fields={key:widget.get('1.0','end-1c') if isinstance(widget,tk.Text) else widget.get() for key,widget in self.fields.items()}
        self.fill_button.config(state='disabled');self.run_button.config(state='disabled');self.status_text('Filling software fields from your input…')
        def work():
            try:
                draft=fill_form(self.store,fields,MODULES)
                self.after(0,lambda:self.finish_fill(draft,None))
            except Exception as exc:
                self.after(0,lambda error=str(exc):self.finish_fill(None,error))
        threading.Thread(target=work,daemon=True).start()

    def finish_fill(self,draft,error):
        if self.active=='assistant':
            self.fill_button.config(state='normal');self.run_button.config(state='normal')
        if error:
            self.status_text(error);messagebox.showerror('Could not fill form',error);return
        self.navigate(draft['kind'])
        for key,value in draft['fields'].items():
            widget=self.fields[key]
            if isinstance(widget,tk.Text):widget.delete('1.0','end');widget.insert('1.0',value)
            else:widget.delete(0,'end');widget.insert(0,value)
        missing=', '.join(draft['missing'])
        notice='Review the filled fields, then generate and save.'
        if missing:notice='Missing information: '+missing+'. Enter these values before saving.'
        self.status_text(f'Form filled ({draft["engine"]}). {notice}')
        self.result.config(state='normal');self.result.delete('1.0','end');self.result.insert('1.0',notice);self.result.config(state='disabled')

    def finish(self,record,error):
        if hasattr(self,'run_button') and self.run_button.winfo_exists():self.run_button.config(state='normal')
        if error:self.status_text(error);messagebox.showerror('Unable to complete',error);return
        self.show_record(record);self.refresh()

    def export(self):
        if not self.selected:messagebox.showinfo('Export','Select or generate a record first.');return
        filename=filedialog.asksaveasfilename(defaultextension='.txt',initialfile=f'record-{self.selected["id"]}.txt',filetypes=[('Text','*.txt')])
        if filename:Path(filename).write_text(render_record(self.selected),encoding='utf-8');self.status_text('Record exported.')

    def load_csv(self):
        filename=filedialog.askopenfilename(filetypes=[('CSV files','*.csv')])
        if filename:
            try:records=import_csv(self.store,Path(filename).read_text(encoding='utf-8-sig'));self.refresh();self.status_text(f'Imported {len(records)} records.')
            except (OSError,ValueError) as exc:messagebox.showerror('Import failed',str(exc))

    def save_website(self):
        url=self.website.get().strip()
        if url and (urlsplit(url).scheme not in ('http','https') or not urlsplit(url).hostname):messagebox.showerror('Website','Enter a complete HTTP(S) URL.');return
        self.store.setting('website',url);self.status_text('Website link saved.')

    def open_website(self):
        url=self.store.setting('website')
        if url:webbrowser.open(url)
        else:messagebox.showinfo('Website','Save a website URL first.')

    def open_web(self):
        if self.server is None:
            try:self.server=start_server(self.store,8765)
            except OSError:self.server=start_server(self.store,0)
        webbrowser.open(f'http://127.0.0.1:{self.server.server_port}/');self.status_text('Web companion running in your default browser.')

    def close(self):
        if self.server:self.server.shutdown();self.server.server_close()
        self.destroy()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--db');args=parser.parse_args()
    Workspace(Store(args.db)).mainloop()
