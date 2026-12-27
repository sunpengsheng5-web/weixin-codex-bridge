"""One background reader per window, with generation checks on the Tk thread."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sessions import Catalog


def _rows(catalog,query,page):
    items=catalog.list(query=query,page=page,lookahead=True)
    shown=items[:Catalog.PAGE_SIZE]
    rows=[(r["id"],(r["title"],Path(r["cwd"]).name,r["updated"])) for r in shown]
    return rows,{r["id"]:r["cwd"] for r in shown},len(items)>len(shown)


class SessionSearch:
    def __init__(self,root):
        self.root=root
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix="SessionList")
        self.serial=0
        self.timer=None
        self.future=None
        self.applied=None
        root.bind("<Destroy>",self.close,add=True)

    def close(self,event):
        if event.widget is self.root:
            self.cancel()
            self.pool.shutdown(wait=False,cancel_futures=True)

    def cancel(self):
        self.serial+=1
        self.applied=None
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer=None
        if self.future is not None:
            self.future.cancel()
            self.future=None

    def request(self,catalog,query,page,deliver,*,debounce=False):
        self.cancel()
        serial=self.serial

        def submit():
            if serial!=self.serial:
                return
            self.future=self.pool.submit(_rows,catalog,query,page)
            self.timer=self.root.after(15,collect)

        def collect():
            if serial!=self.serial:
                return
            if not self.future.done():
                self.timer=self.root.after(15,collect)
                return
            self.timer=None
            future,self.future=self.future,None
            try:
                rows=future.result()
            except (RuntimeError,ValueError,OSError,TypeError,KeyError):
                rows=None
            if deliver(rows):
                self.applied=(query,page)

        self.timer=self.root.after(160 if debounce else 0,submit)
