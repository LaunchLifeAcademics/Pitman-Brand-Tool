"""Windows launcher for the existing local HTML Brand Reviewer."""
import sys
import threading
import webbrowser
import tkinter as tk
from tkinter import ttk, messagebox
import brand_reviewer as app


def self_test():
    import http.client
    server=app.ThreadingHTTPServer(('127.0.0.1',0),app.Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        client=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=15)
        client.request('GET','/')
        response=client.getresponse()
        data=response.read().decode('utf-8')
        assert response.status==200
        assert '__TOKEN__' not in data
        assert 'Brand Reviewer' in data
        assert response.getheader('Content-Type').lower().endswith('charset=utf-8')
        client.close()
        return 0
    except Exception:
        return 1
    finally:
        server.shutdown()
        server.server_close()


def main():
    root=tk.Tk()
    root.title('Pitman Training | Brand Reviewer')
    root.geometry('460x235')
    root.resizable(False,False)
    frame=ttk.Frame(root,padding=24)
    frame.pack(fill='both',expand=True)
    ttk.Label(frame,text='Pitman Training',font=('Arial',19,'bold')).pack(anchor='w')
    ttk.Label(frame,text='Brand Reviewer',font=('Arial',14)).pack(anchor='w',pady=(3,12))
    try:
        server=app.ThreadingHTTPServer(('127.0.0.1',0),app.Handler)
    except Exception as error:
        messagebox.showerror('Could not start the tool',str(error),parent=root)
        root.destroy()
        return
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    url='http://127.0.0.1:'+str(server.server_port)
    ttk.Label(frame,text='Running locally. Keep this window open while reviewing.').pack(anchor='w')
    row=ttk.Frame(frame)
    row.pack(anchor='w',pady=18)
    def open_tool():
        if not webbrowser.open(url):
            messagebox.showinfo('Open the tool', 'Open this address in your browser:\n'+url,parent=root)
    def stop():
        if not messagebox.askyesno('Close Brand Reviewer','Have you saved your project? Closing stops the tool.',parent=root):
            return
        server.shutdown()
        server.server_close()
        root.destroy()
    ttk.Button(row,text='Open tool',command=open_tool).pack(side='left',padx=(0,10))
    ttk.Button(row,text='Close tool',command=stop).pack(side='left')
    root.protocol('WM_DELETE_WINDOW',stop)
    root.after(500,open_tool)
    root.mainloop()

if __name__=='__main__':
    if '--self-test' in sys.argv:
        sys.exit(self_test())
    main()
