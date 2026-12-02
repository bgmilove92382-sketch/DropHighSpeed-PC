import os
import socket
import struct
import subprocess
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox
import customtkinter as ctk
import qrcode

TCP_PORT = 8888
UDP_PORT = 9999
BUFFER_SIZE = 131072
SAVE_DIR = os.path.join(os.path.expanduser("~"), "Downloads", "DropHighSpeed")
os.makedirs(SAVE_DIR, exist_ok=True)

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


def ensure_firewall_rules():
    try:
        cmd = (
            'netsh advfirewall firewall show rule name="DropHighSpeed" >nul 2>&1 || '
            '(netsh advfirewall firewall add rule name="DropHighSpeed" dir=in action=allow protocol=TCP localport=8888 && '
            'netsh advfirewall firewall add rule name="DropHighSpeedUDP" dir=in action=allow protocol=UDP localport=9999)'
        )
        subprocess.Popen(cmd, shell=True)
    except Exception:
        pass


def get_gateway_ip():
    try:
        out = subprocess.check_output("ipconfig", shell=True, text=True, errors="ignore")
        for line in out.splitlines():
            if "Default Gateway" in line and ":" in line:
                gw = line.split(":")[-1].strip()
                if gw and "." in gw and not gw.startswith("0."):
                    return gw
    except Exception:
        pass
    ip = get_local_ip()
    if ip.startswith("192.168."):
        return ip.rsplit(".", 1)[0] + ".1"
    return None


def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def format_size(size_bytes):
    if size_bytes < 1024:
        return f"{size_bytes} B"
    kb = size_bytes / 1024.0
    if kb < 1024:
        return f"{kb:.1f} KB"
    mb = kb / 1024.0
    if mb < 1024:
        return f"{mb:.2f} MB"
    return f"{mb / 1024.0:.2f} GB"


def get_device_name():
    return f"{socket.gethostname()} (PC)"


def get_unique_path(directory, filename):
    base, ext = os.path.splitext(filename)
    candidate = os.path.join(directory, filename)
    counter = 1
    while os.path.exists(candidate):
        candidate = os.path.join(directory, f"{base}_{counter}{ext}")
        counter += 1
    return candidate


def write_java_utf(sock_file, text):
    encoded = text.encode("utf-8")
    sock_file.write(struct.pack(">H", len(encoded)))
    sock_file.write(encoded)


def read_java_utf(sock_file):
    raw_len = sock_file.read(2)
    if len(raw_len) < 2:
        return ""
    length = struct.unpack(">H", raw_len)[0]
    return sock_file.read(length).decode("utf-8", errors="replace")


class DropHighSpeedPC(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Drop High Speed — PC Edition v3.4 (Zero-Firewall)")
        self.geometry("880x620")
        self.configure(fg_color="#05080F")

        self.running = True
        self.selected_files = []
        self.paired_mobile_ip = None
        self.paired_mobile_name = None
        self.last_qr_payload = ""

        ensure_firewall_rules()
        self.build_ui()
        threading.Thread(target=self.start_receiver_server, daemon=True).start()
        threading.Thread(target=self.start_udp_beacon, daemon=True).start()
        threading.Thread(target=self.start_udp_listener, daemon=True).start()
        threading.Thread(target=self.start_gateway_auto_probe, daemon=True).start()

    def build_ui(self):
        header = ctk.CTkFrame(self, fg_color="#0044CC", corner_radius=0, height=60)
        header.pack(fill="x")
        ctk.CTkLabel(
            header,
            text="⚡ Drop High Speed — PC Edition",
            font=("Segoe UI", 19, "bold"),
            text_color="#FFFFFF",
        ).pack(side="left", padx=20, pady=14)

        self.lbl_net_badge = ctk.CTkLabel(
            header,
            text=f"📡 {get_device_name()} • Waiting for Mobile Scan",
            font=("Segoe UI", 12, "bold"),
            text_color="#00E5FF",
            fg_color="#0A192F",
            corner_radius=12,
            padx=12,
            pady=5,
        )
        self.lbl_net_badge.pack(side="right", padx=20)

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=18, pady=14)
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        left_card = ctk.CTkFrame(body, fg_color="#11161F", corner_radius=18, border_width=1, border_color="#1E293B")
        left_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        ctk.CTkLabel(left_card, text="🔗 Pair & Receive on PC", font=("Segoe UI", 18, "bold"), text_color="#FFFFFF").pack(pady=(14, 2))
        ctk.CTkLabel(left_card, text="Scan this QR from Mobile once to connect both ways", font=("Segoe UI", 11), text_color="#94A3B8").pack()

        qr_holder = ctk.CTkFrame(left_card, fg_color="#FFFFFF", corner_radius=12)
        qr_holder.pack(pady=12)
        self.qr_canvas = tk.Canvas(qr_holder, width=190, height=190, bg="#FFFFFF", highlightthickness=0)
        self.qr_canvas.pack(padx=10, pady=10)
        self.refresh_qr()

        self.lbl_recv_status = ctk.CTkLabel(left_card, text="Ready • Scan QR from Mobile camera", font=("Segoe UI", 13, "bold"), text_color="#00E5FF")
        self.lbl_recv_status.pack(pady=(4, 6))

        self.prog_recv = ctk.CTkProgressBar(left_card, width=300, progress_color="#00E5FF")
        self.prog_recv.set(0)
        self.prog_recv.pack(pady=4)

        self.lbl_recv_speed = ctk.CTkLabel(left_card, text="Saved in: Downloads\\DropHighSpeed", font=("Segoe UI", 11), text_color="#94A3B8")
        self.lbl_recv_speed.pack(pady=(4, 10))

        ctk.CTkButton(
            left_card,
            text="📂 Open Received Files Folder",
            height=38,
            fg_color="#0E2942",
            border_width=1,
            border_color="#00E5FF",
            text_color="#00E5FF",
            hover_color="#163B5C",
            font=("Segoe UI", 12, "bold"),
            command=lambda: os.startfile(SAVE_DIR),
        ).pack(pady=(4, 14))

        right_card = ctk.CTkFrame(body, fg_color="#11161F", corner_radius=18, border_width=1, border_color="#1E293B")
        right_card.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

        ctk.CTkLabel(right_card, text="➤ Send to Mobile", font=("Segoe UI", 18, "bold"), text_color="#FFFFFF").pack(pady=(14, 2))

        btn_row = ctk.CTkFrame(right_card, fg_color="transparent")
        btn_row.pack(pady=(8, 4))

        ctk.CTkButton(
            btn_row,
            text="➕ Add Files",
            width=125,
            height=34,
            fg_color="#0066FF",
            hover_color="#0052CC",
            font=("Segoe UI", 12, "bold"),
            command=self.pick_files,
        ).pack(side="left", padx=4)

        ctk.CTkButton(
            btn_row,
            text="📁 Add Folder",
            width=125,
            height=34,
            fg_color="#0E2942",
            border_width=1,
            border_color="#00E5FF",
            text_color="#00E5FF",
            font=("Segoe UI", 12, "bold"),
            command=self.pick_folder,
        ).pack(side="left", padx=4)

        ctk.CTkButton(
            btn_row,
            text="🗑 Clear",
            width=75,
            height=34,
            fg_color="#1E293B",
            text_color="#FFFFFF",
            font=("Segoe UI", 12),
            command=self.clear_files,
        ).pack(side="left", padx=4)

        self.lbl_selected_files = ctk.CTkLabel(right_card, text="Selected Files (0):", font=("Segoe UI", 12, "bold"), text_color="#00E5FF")
        self.lbl_selected_files.pack(anchor="w", padx=18, pady=(6, 2))

        self.files_scroll = ctk.CTkScrollableFrame(right_card, height=145, fg_color="#0A101D", corner_radius=10)
        self.files_scroll.pack(fill="x", padx=16, pady=(0, 8))

        radar_box = ctk.CTkFrame(right_card, fg_color="#0A101D", corner_radius=12)
        radar_box.pack(fill="x", padx=16, pady=6)

        self.lbl_radar = ctk.CTkLabel(radar_box, text="🔍 Waiting for Mobile to scan QR or open app...", font=("Segoe UI", 11), text_color="#94A3B8")
        self.lbl_radar.pack(pady=(6, 4))

        self.btn_send_to_mobile = ctk.CTkButton(
            radar_box,
            text="➤ SEND TO MOBILE",
            height=40,
            fg_color="#00B4FF",
            text_color="#000000",
            font=("Segoe UI", 13, "bold"),
            state="disabled",
            command=self.trigger_send,
        )
        self.btn_send_to_mobile.pack(fill="x", padx=12, pady=(2, 8))

        self.lbl_send_status = ctk.CTkLabel(right_card, text="Ready to transfer", font=("Segoe UI", 12, "bold"), text_color="#FFFFFF")
        self.lbl_send_status.pack(pady=(4, 2))

        self.prog_send = ctk.CTkProgressBar(right_card, width=320, progress_color="#00E5FF")
        self.prog_send.set(0)
        self.prog_send.pack(pady=4)

        self.lbl_send_speed = ctk.CTkLabel(right_card, text="0.00 MB/s", font=("Segoe UI", 12, "bold"), text_color="#00E5FF")
        self.lbl_send_speed.pack(pady=(2, 10))

    def render_selected_files(self):
        for widget in self.files_scroll.winfo_children():
            widget.destroy()

        total_bytes = sum(os.path.getsize(p) for p in self.selected_files if os.path.exists(p))
        self.lbl_selected_files.configure(text=f"Selected Files ({len(self.selected_files)} • {format_size(total_bytes)}):")

        if not self.selected_files:
            ctk.CTkLabel(self.files_scroll, text="No files selected yet. Click '+ Add Files' above.", text_color="#64748B", font=("Segoe UI", 11)).pack(pady=22)
            return

        for idx, path in enumerate(self.selected_files):
            row = ctk.CTkFrame(self.files_scroll, fg_color="#11161F", corner_radius=8)
            row.pack(fill="x", pady=2, padx=2)
            fname = os.path.basename(path)
            fsize = format_size(os.path.getsize(path)) if os.path.exists(path) else "0 B"
            ctk.CTkLabel(row, text=f"📄 {fname}", font=("Segoe UI", 11, "bold"), text_color="#FFFFFF", anchor="w").pack(side="left", padx=8, pady=4, fill="x", expand=True)
            ctk.CTkLabel(row, text=fsize, font=("Segoe UI", 10), text_color="#00E5FF").pack(side="left", padx=6)
            ctk.CTkButton(
                row,
                text="✕",
                width=24,
                height=22,
                fg_color="transparent",
                text_color="#FF5555",
                hover_color="#2A1215",
                command=lambda i=idx: self.remove_file(i),
            ).pack(side="right", padx=4)

    def remove_file(self, index):
        if 0 <= index < len(self.selected_files):
            self.selected_files.pop(index)
            self.render_selected_files()

    def clear_files(self):
        self.selected_files.clear()
        self.render_selected_files()

    def refresh_qr(self):
        ip = get_local_ip()
        if ip.startswith("127.") or ip == "0.0.0.0":
            self.qr_canvas.delete("all")
            self.qr_canvas.create_text(95, 85, text="Connect PC Wi-Fi\nto Phone Hotspot\nfirst!", fill="#CC0000", font=("Segoe UI", 11, "bold"), justify="center")
            self.lbl_recv_status.configure(text="⚠️ PC Wi-Fi Disconnected — Connect to Phone Hotspot")
            self.after(2500, self.refresh_qr)
            return
        payload = f"DROPHS://{ip}:{TCP_PORT}"
        if payload != self.last_qr_payload:
            self.last_qr_payload = payload
            qr = qrcode.QRCode(border=1)
            qr.add_data(payload)
            qr.make(fit=True)
            matrix = qr.get_matrix()
            self.qr_canvas.delete("all")
            size = len(matrix)
            scale = 190.0 / size
            for r in range(size):
                for c in range(size):
                    if matrix[r][c]:
                        x1, y1 = c * scale, r * scale
                        self.qr_canvas.create_rectangle(x1, y1, x1 + scale, y1 + scale, fill="#000000", outline="")
        self.after(4000, self.refresh_qr)

    def pick_files(self):
        paths = filedialog.askopenfilenames(title="Select Files to Send to Mobile")
        if paths:
            for p in paths:
                if p not in self.selected_files:
                    self.selected_files.append(p)
            self.render_selected_files()

    def pick_folder(self):
        folder = filedialog.askdirectory(title="Select Folder to Send to Mobile")
        if folder:
            for root, _, files in os.walk(folder):
                for f in files:
                    full = os.path.join(root, f)
                    if full not in self.selected_files:
                        self.selected_files.append(full)
            self.render_selected_files()

    def register_paired_mobile(self, mobile_ip, mobile_name):
        self.paired_mobile_ip = mobile_ip
        self.paired_mobile_name = mobile_name
        self.after(0, lambda n=mobile_name: self.on_mobile_paired_ui(n))

    def on_mobile_paired_ui(self, name):
        self.lbl_net_badge.configure(text=f"🔗 Paired with {name}")
        self.lbl_radar.configure(text=f"✅ Connected Two-Way with: {name}", text_color="#00E5FF")
        self.btn_send_to_mobile.configure(text=f"➤ SEND TO {name.upper()}", state="normal")

    def start_gateway_auto_probe(self):
        while self.running:
            try:
                gw = get_gateway_ip()
                if gw and gw != get_local_ip():
                    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    s.settimeout(1.2)
                    if s.connect_ex((gw, TCP_PORT)) == 0:
                        s.close()
                        if self.paired_mobile_ip != gw:
                            self.register_paired_mobile(gw, "Connected Phone")
                    else:
                        s.close()
            except Exception:
                pass
            time.sleep(2.0)

    def start_udp_beacon(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        name = get_device_name()
        while self.running:
            try:
                ip = get_local_ip()
                if ip != "127.0.0.1":
                    msg = f"DROPHS|{name}|{ip}|⚡ PC Wi-Fi / LAN".encode("utf-8")
                    sock.sendto(msg, ("255.255.255.255", UDP_PORT))
            except Exception:
                pass
            time.sleep(1.0)

    def start_udp_listener(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("", UDP_PORT))
        sock.settimeout(1.2)
        my_ip = get_local_ip()
        while self.running:
            try:
                data, addr = sock.recvfrom(512)
                sender_ip = addr[0]
                if sender_ip == my_ip:
                    continue
                msg = data.decode("utf-8", errors="ignore")
                if msg.startswith("DROPHS|"):
                    parts = msg.split("|")
                    if len(parts) >= 2:
                        self.register_paired_mobile(sender_ip, parts[1])
            except Exception:
                pass

    def trigger_send(self):
        if not self.selected_files:
            messagebox.showwarning("No Files", "Click '+ Add Files' first!")
            return
        if not self.paired_mobile_ip:
            messagebox.showwarning("Not Paired", "Connect PC to Phone Wi-Fi or scan QR first!")
            return
        files_to_send = list(self.selected_files)
        threading.Thread(target=self.send_worker, args=(self.paired_mobile_ip, files_to_send), daemon=True).start()

    def send_worker(self, target_ip, file_paths):
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.settimeout(7.0)
            sock.connect((target_ip, TCP_PORT))
            sock.settimeout(None)

            out_stream = sock.makefile("wb", buffering=BUFFER_SIZE)
            in_stream = sock.makefile("rb")

            total = len(file_paths)
            out_stream.write(struct.pack(">I", total))

            for idx, path in enumerate(file_paths, start=1):
                fname = os.path.basename(path)
                fsize = os.path.getsize(path)
                write_java_utf(out_stream, fname)
                out_stream.write(struct.pack(">Q", fsize))

                sent = 0
                start_t = time.time()
                last_ui = start_t
                with open(path, "rb") as f:
                    while True:
                        chunk = f.read(BUFFER_SIZE)
                        if not chunk:
                            break
                        out_stream.write(chunk)
                        sent += len(chunk)
                        now = time.time()
                        if now - last_ui >= 0.15 or sent == fsize:
                            elapsed = max(now - start_t, 0.05)
                            mbps = (sent / (1024 * 1024)) / elapsed
                            pct = (sent / fsize) if fsize > 0 else 1.0
                            self.after(0, lambda fn=fname, i=idx, t=total, p=pct, s=mbps: self.update_send_ui(fn, i, t, p, s))
                            last_ui = now
                out_stream.flush()

            sock.settimeout(5.0)
            try:
                in_stream.read(1)
            except Exception:
                pass

            self.after(0, lambda t=total: self.finish_send_ui(t))
        except Exception as e:
            self.after(0, lambda err=str(e): self.lbl_send_status.configure(text=f"❌ Failed: {err}"))
        finally:
            if sock:
                try:
                    sock.close()
                except Exception:
                    pass

    def update_send_ui(self, fname, idx, total, pct, mbps):
        self.lbl_send_status.configure(text=f"[{idx}/{total}] {fname}")
        self.prog_send.set(pct)
        self.lbl_send_speed.configure(text=f"{mbps:.2f} MB/s • {int(pct * 100)}%")

    def finish_send_ui(self, total):
        self.prog_send.set(1.0)
        self.lbl_send_status.configure(text=f"✅ Sent {total} file(s) to Mobile!")
        self.selected_files.clear()
        self.render_selected_files()

    def start_receiver_server(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("0.0.0.0", TCP_PORT))
        srv.listen(5)

        while self.running:
            try:
                client, addr = srv.accept()
                client_ip = addr[0]
                client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                in_stream = client.makefile("rb", buffering=BUFFER_SIZE)
                out_stream = client.makefile("wb")

                raw_total = in_stream.read(4)
                if len(raw_total) < 4:
                    client.close()
                    continue
                total_files = struct.unpack(">I", raw_total)[0]

                if total_files == 0:
                    mobile_name = read_java_utf(in_stream)
                    if not mobile_name:
                        mobile_name = "Mobile Device"
                    self.register_paired_mobile(client_ip, mobile_name)
                    out_stream.write(b"\x01")
                    out_stream.flush()
                    client.close()
                    continue

                if not self.paired_mobile_ip:
                    self.register_paired_mobile(client_ip, "Connected Mobile")

                for idx in range(1, total_files + 1):
                    fname = read_java_utf(in_stream)
                    raw_size = in_stream.read(8)
                    fsize = struct.unpack(">Q", raw_size)[0]

                    out_path = get_unique_path(SAVE_DIR, fname)
                    received = 0
                    start_t = time.time()
                    last_ui = start_t

                    with open(out_path, "wb") as f:
                        while received < fsize:
                            to_read = min(BUFFER_SIZE, fsize - received)
                            chunk = in_stream.read(to_read)
                            if not chunk:
                                break
                            f.write(chunk)
                            received += len(chunk)
                            now = time.time()
                            if now - last_ui >= 0.15 or received == fsize:
                                elapsed = max(now - start_t, 0.05)
                                mbps = (received / (1024 * 1024)) / elapsed
                                pct = (received / fsize) if fsize > 0 else 1.0
                                self.after(0, lambda fn=fname, i=idx, t=total_files, p=pct, s=mbps: self.update_recv_ui(fn, i, t, p, s))
                                last_ui = now

                out_stream.write(b"\x01")
                out_stream.flush()
                time.sleep(0.2)
                client.close()
                self.after(0, lambda t=total_files: self.finish_recv_ui(t))
            except Exception:
                pass

    def update_recv_ui(self, fname, idx, total, pct, mbps):
        self.lbl_recv_status.configure(text=f"Receiving [{idx}/{total}]: {fname}")
        self.prog_recv.set(pct)
        self.lbl_recv_speed.configure(text=f"{mbps:.2f} MB/s • {int(pct * 100)}%")

    def finish_recv_ui(self, total):
        self.prog_recv.set(1.0)
        self.lbl_recv_status.configure(text=f"✅ Received {total} file(s)!")
        self.lbl_recv_speed.configure(text="Saved in: Downloads\\DropHighSpeed")


if __name__ == "__main__":
    app = DropHighSpeedPC()
    app.render_selected_files()
    app.mainloop()
