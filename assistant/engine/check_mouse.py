"""Opt-in local smoke test. Only clicks the two controls owned by this process."""
import tkinter as tk
from controller import Desktop, execute

def main():
    desktop = Desktop()
    root = tk.Tk()
    root.title('DeepSeer 鼠标自检')
    root.geometry('420x160')
    root.attributes('-topmost', True)
    hits = []
    tk.Label(root, text='独立测试窗口 · 验证两次点击后自动关闭').pack(pady=10)
    steps = []
    for i, label in enumerate(('模拟打开精灵', '模拟选择精灵')):
        x = 110 + 200*i
        tk.Button(root, text=label, command=lambda i=i: hits.append(i)).place(
            x=x, y=95, width=155, height=55, anchor='center')
        steps.append({'xy': [x, 95]})
    root.update()
    root.focus_force()
    root.update()
    owner = desktop.u.GetAncestor(root.winfo_id(), 2)
    def check():
        hwnd, size = desktop.window()
        if not owner or hwnd != owner:
            print('SKIP: test window not in foreground')
            root.destroy()
            return
        def valid():
            return desktop.window() == (owner, size) and not desktop.down(0x78)
        def work():
            try:
                execute({'plan': {'keys':['test'], 'token':[1,'fight',1]}},
                        {'buttons':{'test':steps}, 'window':size}, desktop, owner, set(), valid)
            finally:
                root.after(250, root.destroy)
        import threading
        threading.Thread(target=work, daemon=True).start()
    root.after(400, check)
    root.after(5000, root.destroy)
    root.mainloop()
    print('Button callbacks:', hits)
    if hits != [0, 1]:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
