$code = @'
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.IO;

public static class PromoCompositor
{
    private static GraphicsPath RoundedRect(RectangleF bounds, float radius)
    {
        float d = radius * 2f;
        var path = new GraphicsPath();
        path.AddArc(bounds.X, bounds.Y, d, d, 180, 90);
        path.AddArc(bounds.Right - d, bounds.Y, d, d, 270, 90);
        path.AddArc(bounds.Right - d, bounds.Bottom - d, d, d, 0, 90);
        path.AddArc(bounds.X, bounds.Bottom - d, d, d, 90, 90);
        path.CloseFigure();
        return path;
    }

    private static void FillRounded(Graphics g, Brush brush, RectangleF rect, float radius)
    {
        using (var path = RoundedRect(rect, radius))
            g.FillPath(brush, path);
    }

    private static void DrawRounded(Graphics g, Pen pen, RectangleF rect, float radius)
    {
        using (var path = RoundedRect(rect, radius))
            g.DrawPath(pen, path);
    }

    private static void DrawImageWithAlpha(Graphics g, Image img, Rectangle dest, float alpha)
    {
        if (alpha <= 0.001f) return;
        if (alpha >= 0.999f)
        {
            g.DrawImage(img, dest);
            return;
        }
        var cm = new ColorMatrix { Matrix33 = alpha };
        using (var attrs = new ImageAttributes())
        {
            attrs.SetColorMatrix(cm, ColorMatrixFlag.Default, ColorAdjustType.Bitmap);
            g.DrawImage(img, dest, 0, 0, img.Width, img.Height, GraphicsUnit.Pixel, attrs);
        }
    }

    public static void BuildCoverBanner(string livingPath, string steelPath, string outPath)
    {
        using (var living = Image.FromFile(livingPath))
        using (var steel = Image.FromFile(steelPath))
        using (var bmp = new Bitmap(1920, 1080, PixelFormat.Format32bppArgb))
        using (var g = Graphics.FromImage(bmp))
        {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.InterpolationMode = InterpolationMode.HighQualityBicubic;
            g.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;

            // Background hero living room shifted slightly right
            g.DrawImage(living, new Rectangle(240, 0, 1680, 1080));

            // Smooth dark gradient from left for crisp typography
            using (var lg = new LinearGradientBrush(
                new Point(0, 0), new Point(1220, 0),
                Color.FromArgb(255, 11, 17, 32),
                Color.FromArgb(0, 11, 17, 32)))
            {
                var blend = new ColorBlend(3)
                {
                    Colors = new[] {
                        Color.FromArgb(255, 11, 17, 32),
                        Color.FromArgb(240, 15, 23, 42),
                        Color.FromArgb(0, 15, 23, 42)
                    },
                    Positions = new[] { 0.0f, 0.52f, 1.0f }
                };
                lg.InterpolationColors = blend;
                g.FillRectangle(lg, 0, 0, 1220, 1080);
            }

            // Top badge
            var badgeRect = new RectangleF(84, 96, 370, 44);
            using (var b = new SolidBrush(Color.FromArgb(40, 251, 146, 60)))
            using (var p = new Pen(Color.FromArgb(220, 251, 146, 60), 1.6f))
            {
                FillRounded(g, b, badgeRect, 22);
                DrawRounded(g, p, badgeRect, 22);
            }
            using (var f = new Font("Segoe UI", 13.5f, FontStyle.Bold))
            using (var tb = new SolidBrush(Color.FromArgb(255, 253, 186, 116)))
                g.DrawString("BY FoS   •   BLENDER 4.2 – 5.3+", f, tb, 108, 106);

            // Title & Subtitle
            using (var fTitle = new Font("Segoe UI", 64f, FontStyle.Bold))
            using (var fSub = new Font("Segoe UI", 34f, FontStyle.Bold))
            using (var fLead = new Font("Segoe UI", 20f, FontStyle.Regular))
            using (var white = new SolidBrush(Color.White))
            using (var cyan = new SolidBrush(Color.FromArgb(255, 56, 189, 248)))
            using (var muted = new SolidBrush(Color.FromArgb(230, 203, 213, 225)))
            {
                g.DrawString("FoS Bridge", fTitle, white, 78, 165);
                g.DrawString("for Blender & Antigravity", fSub, cyan, 82, 272);
                g.DrawString("Control your live Blender session from AI prompts.\nZero dependencies. Instant viewport vision. Auto Ctrl+Z.", fLead, muted, 84, 355);
            }

            // Feature chips
            string[] bullets = {
                "Live MCP Bridge (10 Built-in Blender Tools)",
                "Automatic Viewport Capture & Visual Review",
                "Zero Python Dependencies  •  1-Click Install",
                "Localhost Only  •  Safe Auto Undo Push"
            };
            using (var fChip = new Font("Segoe UI", 16f, FontStyle.Bold))
            using (var bgChip = new SolidBrush(Color.FromArgb(195, 30, 41, 59)))
            using (var bdChip = new Pen(Color.FromArgb(140, 71, 85, 105), 1.5f))
            using (var green = new SolidBrush(Color.FromArgb(255, 52, 211, 153)))
            using (var white = new SolidBrush(Color.FromArgb(245, 248, 250, 252)))
            {
                float cy = 485;
                foreach (var text in bullets)
                {
                    var r = new RectangleF(84, cy, 560, 54);
                    FillRounded(g, bgChip, r, 12);
                    DrawRounded(g, bdChip, r, 12);
                    g.FillEllipse(green, 106, cy + 20, 14, 14);
                    g.DrawString(text, fChip, white, 134, cy + 13);
                    cy += 70;
                }
            }

            // Footer credit
            using (var fFoot = new Font("Segoe UI", 13f, FontStyle.Regular))
            using (var slate = new SolidBrush(Color.FromArgb(180, 148, 163, 184)))
                g.DrawString("Windows  •  macOS  •  Linux   |   GPL-3.0-or-later   |   v0.1.0", fFoot, slate, 86, 986);

            // Inset card bottom-right showing precision steel CAD structure
            var cardRect = new RectangleF(1400, 742, 464, 286);
            using (var shadow = new SolidBrush(Color.FromArgb(150, 0, 0, 0)))
                FillRounded(g, shadow, new RectangleF(1408, 752, 464, 286), 16);
            using (var cardBg = new SolidBrush(Color.FromArgb(245, 15, 23, 42)))
            using (var cardPen = new Pen(Color.FromArgb(200, 100, 116, 139), 2f))
            {
                FillRounded(g, cardBg, cardRect, 16);
                g.DrawImage(steel, new Rectangle(1412, 754, 440, 224));
                DrawRounded(g, cardPen, cardRect, 16);
            }
            using (var fCap = new Font("Segoe UI", 11.2f, FontStyle.Bold))
            using (var tb = new SolidBrush(Color.FromArgb(240, 226, 232, 240)))
                g.DrawString("Precision Structures & ArchViz  •  100% Generated Live", fCap, tb, 1420, 991);

            bmp.Save(outPath, ImageFormat.Png);
        }
    }

    public static void RenderVideoFrames(string blenderFramesDir, string outFramesDir)
    {
        Directory.CreateDirectory(outFramesDir);

        var stage0 = Image.FromFile(Path.Combine(blenderFramesDir, "stage_0_empty.png"));
        var stage1 = Image.FromFile(Path.Combine(blenderFramesDir, "stage_1_room.png"));
        var stage2 = Image.FromFile(Path.Combine(blenderFramesDir, "stage_2_furniture.png"));
        var stage3 = Image.FromFile(Path.Combine(blenderFramesDir, "stage_3_complete.png"));

        var glide = new List<Image>();
        for (int i = 0; i < 48; i++)
        {
            string gp = Path.Combine(blenderFramesDir, string.Format("glide_{0:D3}.png", i));
            if (File.Exists(gp)) glide.Add(Image.FromFile(gp));
        }

        string fullPrompt = "Create a modern living room with oak parquet, slatted TV wall, L-shaped sofa, warm window light, and indoor plant.";
        int totalFrames = 312; // 13.0 seconds @ 24 fps

        var vpRect = new Rectangle(620, 74, 1300, 1006);

        using (var bmp = new Bitmap(1920, 1080, PixelFormat.Format32bppArgb))
        using (var g = Graphics.FromImage(bmp))
        using (var fBrand = new Font("Segoe UI", 13f, FontStyle.Bold))
        using (var fSmall = new Font("Segoe UI", 10.5f, FontStyle.Regular))
        using (var fSmallBold = new Font("Segoe UI", 10.5f, FontStyle.Bold))
        using (var fChat = new Font("Segoe UI", 13f, FontStyle.Regular))
        using (var fChatBold = new Font("Segoe UI", 12.5f, FontStyle.Bold))
        using (var fMono = new Font("Consolas", 10f, FontStyle.Regular))
        using (var fMonoBold = new Font("Consolas", 10.5f, FontStyle.Bold))
        using (var brBg = new SolidBrush(Color.FromArgb(255, 11, 17, 32)))
        using (var brTop = new SolidBrush(Color.FromArgb(255, 15, 23, 42)))
        using (var brVpBar = new SolidBrush(Color.FromArgb(255, 30, 32, 36)))
        using (var brPanel = new SolidBrush(Color.FromArgb(255, 17, 24, 39)))
        using (var brUser = new SolidBrush(Color.FromArgb(255, 30, 58, 138)))
        using (var brCard = new SolidBrush(Color.FromArgb(255, 24, 34, 52)))
        using (var brCardDone = new SolidBrush(Color.FromArgb(255, 17, 36, 46)))
        using (var brInput = new SolidBrush(Color.FromArgb(255, 22, 31, 48)))
        using (var brWhite = new SolidBrush(Color.FromArgb(245, 248, 250, 252)))
        using (var brMuted = new SolidBrush(Color.FromArgb(210, 148, 163, 184)))
        using (var brCyan = new SolidBrush(Color.FromArgb(255, 56, 189, 248)))
        using (var brOrange = new SolidBrush(Color.FromArgb(255, 251, 146, 60)))
        using (var brGreen = new SolidBrush(Color.FromArgb(255, 52, 211, 153)))
        using (var brNPanel = new SolidBrush(Color.FromArgb(218, 24, 26, 30)))
        using (var penDivider = new Pen(Color.FromArgb(255, 38, 49, 68), 1.5f))
        using (var penCard = new Pen(Color.FromArgb(180, 51, 65, 85), 1.2f))
        using (var penActive = new Pen(Color.FromArgb(220, 56, 189, 248), 1.5f))
        using (var penDone = new Pen(Color.FromArgb(180, 16, 185, 129), 1.2f))
        {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.InterpolationMode = InterpolationMode.HighQualityBicubic;
            g.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;

            for (int f = 0; f < totalFrames; f++)
            {
                g.Clear(Color.FromArgb(255, 11, 17, 32));

                // 1. RIGHT SIDE: BLENDER 5.1 VIEWPORT RENDERS WITH SMOOTH STAGE CROSSFADES
                if (f < 88)
                {
                    g.DrawImage(stage0, vpRect);
                }
                else if (f < 100)
                {
                    g.DrawImage(stage0, vpRect);
                    DrawImageWithAlpha(g, stage1, vpRect, (f - 88) / 12f);
                }
                else if (f < 142)
                {
                    g.DrawImage(stage1, vpRect);
                }
                else if (f < 154)
                {
                    g.DrawImage(stage1, vpRect);
                    DrawImageWithAlpha(g, stage2, vpRect, (f - 142) / 12f);
                }
                else if (f < 196)
                {
                    g.DrawImage(stage2, vpRect);
                }
                else if (f < 208)
                {
                    g.DrawImage(stage2, vpRect);
                    DrawImageWithAlpha(g, stage3, vpRect, (f - 196) / 12f);
                }
                else if (f < 244)
                {
                    g.DrawImage(stage3, vpRect);
                }
                else
                {
                    int gi = Math.Min(glide.Count - 1, (int)((f - 244) * (glide.Count - 1) / (float)(totalFrames - 245)));
                    g.DrawImage(glide[Math.Max(0, gi)], vpRect);
                }

                // 2. BLENDER SUB-HEADER BAR (Right side y=44..74)
                g.FillRectangle(brVpBar, 620, 44, 1300, 30);
                g.DrawString("Blender 5.1   |   Object Mode    View    Select    Add    Object", fSmall, brMuted, 636, 51);
                g.DrawString(f >= 88 ? "Collection: Soggiorno_Moderno" : "Collection: Scene", fSmallBold, brOrange, 1140, 51);
                g.DrawString("Viewport Shading: Cycles RTX (AgX)", fSmall, brCyan, 1650, 51);

                // 3. FLOATING BLENDER N-PANEL ("Antigravity Bridge") top-right of viewport
                var np = new RectangleF(1612, 90, 290, 246);
                FillRounded(g, brNPanel, np, 10);
                DrawRounded(g, penCard, np, 10);
                g.DrawString("Antigravity Bridge (FoS)", fSmallBold, brWhite, 1626, 100);
                g.FillEllipse(brGreen, 1628, 128, 10, 10);
                g.DrawString("Connected: 127.0.0.1:9876", fMono, brGreen, 1644, 125);
                g.DrawString("Auto Undo Push: ON   |   Python: ON", fSmall, brMuted, 1626, 148);
                g.DrawLine(penDivider, 1624, 174, 1890, 174);
                g.DrawString("Recent Activity", fSmallBold, brMuted, 1626, 181);

                var logs = new List<string>();
                if (f >= 238) logs.Add("[16:20:09] capture_viewport (310ms)");
                if (f >= 196) logs.Add("[16:20:07] execute_python (74ms)");
                if (f >= 142) logs.Add("[16:20:04] execute_python (61ms)");
                if (f >= 88)  logs.Add("[16:20:02] execute_python (48ms)");
                if (f >= 64)  logs.Add("[16:20:01] ping (2ms)");
                if (logs.Count == 0) logs.Add("Listening for Antigravity...");

                float ly = 204;
                foreach (var logLine in logs)
                {
                    if (ly > 316) break;
                    g.DrawString(logLine, fMono, logLine.StartsWith("[") ? brWhite : brMuted, 1626, ly);
                    ly += 22;
                }

                // 4. TOP MASTER WINDOW HEADER BAR (0..44px)
                g.FillRectangle(brTop, 0, 0, 1920, 44);
                g.DrawLine(penDivider, 0, 44, 1920, 44);
                // Traffic light dots
                g.FillEllipse(new SolidBrush(Color.FromArgb(255, 239, 68, 68)), 18, 16, 12, 12);
                g.FillEllipse(new SolidBrush(Color.FromArgb(255, 245, 158, 11)), 38, 16, 12, 12);
                g.FillEllipse(new SolidBrush(Color.FromArgb(255, 34, 197, 94)), 58, 16, 12, 12);
                g.DrawString("FoS Bridge  —  Google Antigravity ↔ Blender Live Demo", fBrand, brWhite, 88, 10);

                var statusPill = new RectangleF(1630, 9, 272, 26);
                using (var sb = new SolidBrush(Color.FromArgb(40, 16, 185, 129)))
                    FillRounded(g, sb, statusPill, 13);
                g.FillEllipse(brGreen, 1644, 17, 10, 10);
                g.DrawString("MCP Live • Blender 4.2–5.3+", fSmallBold, brGreen, 1662, 13);

                // 5. LEFT PANE: SIMULATED ANTIGRAVITY CHAT UI (0..620px)
                g.FillRectangle(brPanel, 0, 45, 620, 1035);
                g.DrawLine(penDivider, 620, 44, 620, 1080);

                // Chat header
                g.DrawString("Antigravity Agent", fBrand, brWhite, 24, 62);
                var mcpTag = new RectangleF(424, 60, 172, 26);
                using (var mb = new SolidBrush(Color.FromArgb(45, 56, 189, 248)))
                    FillRounded(g, mb, mcpTag, 13);
                g.DrawString("MCP: blender-bridge", fSmallBold, brCyan, 438, 64);
                g.DrawLine(penDivider, 20, 98, 600, 98);

                // Prompt bubble (appears once sent at frame 60)
                float y = 116;
                if (f >= 60)
                {
                    var uRect = new RectangleF(46, y, 550, 98);
                    FillRounded(g, brUser, uRect, 14);
                    g.DrawString(fullPrompt, fChat, brWhite, new RectangleF(62, y + 12, 520, 80));
                    y += 116;
                }

                // Tool call cards animate sequentially
                if (f >= 64)
                {
                    var r = new RectangleF(24, y, 572, 58);
                    FillRounded(g, brCardDone, r, 10);
                    DrawRounded(g, penDone, r, 10);
                    g.DrawString("✓  blender_ping", fMonoBold, brGreen, 40, y + 10);
                    g.DrawString("Connected to Blender 5.1.0 (BLENDER_EEVEE • Undo ON)", fSmall, brMuted, 40, y + 32);
                    y += 72;
                }

                if (f >= 76)
                {
                    bool done = f >= 100;
                    var r = new RectangleF(24, y, 572, 68);
                    FillRounded(g, done ? brCardDone : brCard, r, 10);
                    DrawRounded(g, done ? penDone : penActive, r, 10);
                    g.DrawString((done ? "✓  " : "⚡ ") + "blender_execute_python", fMonoBold, done ? brGreen : brCyan, 40, y + 10);
                    g.DrawString("Build room shell (5.5×4.9m), oak parquet, window, curtains & slats", fSmall, brWhite, 40, y + 34);
                    y += 82;
                }

                if (f >= 130)
                {
                    bool done = f >= 154;
                    var r = new RectangleF(24, y, 572, 68);
                    FillRounded(g, done ? brCardDone : brCard, r, 10);
                    DrawRounded(g, done ? penDone : penActive, r, 10);
                    g.DrawString((done ? "✓  " : "⚡ ") + "blender_execute_python", fMonoBold, done ? brGreen : brCyan, 40, y + 10);
                    g.DrawString("Model L-sofa, cushions, area rug, oak table, TV console & armchair", fSmall, brWhite, 40, y + 34);
                    y += 82;
                }

                if (f >= 184)
                {
                    bool done = f >= 208;
                    var r = new RectangleF(24, y, 572, 68);
                    FillRounded(g, done ? brCardDone : brCard, r, 10);
                    DrawRounded(g, done ? penDone : penActive, r, 10);
                    g.DrawString((done ? "✓  " : "⚡ ") + "blender_execute_python", fMonoBold, done ? brGreen : brCyan, 40, y + 10);
                    g.DrawString("Add indoor plant, glowing lamp, books, LED strip & AgX sunlight", fSmall, brWhite, 40, y + 34);
                    y += 82;
                }

                if (f >= 232)
                {
                    bool done = f >= 244;
                    var r = new RectangleF(24, y, 572, 62);
                    FillRounded(g, done ? brCardDone : brCard, r, 10);
                    DrawRounded(g, done ? penDone : penActive, r, 10);
                    g.DrawString((done ? "✓  " : "📷 ") + "blender_capture_viewport", fMonoBold, done ? brGreen : brOrange, 40, y + 10);
                    g.DrawString("Visual check passed — 1920×1080 rendered preview verified", fSmall, brMuted, 40, y + 33);
                    y += 78;
                }

                if (f >= 248)
                {
                    var r = new RectangleF(24, y, 572, 118);
                    FillRounded(g, brCard, r, 12);
                    DrawRounded(g, penCard, r, 12);
                    g.DrawString("Living room complete!", fChatBold, brWhite, 42, y + 14);
                    g.DrawString("Generated 143 beveled objects with procedural oak/walnut shaders, warm window lighting, and automatic Ctrl+Z undo checkpoints.", fChat, brMuted, new RectangleF(42, y + 42, 536, 66));
                }

                // Bottom chat composer box (shows typing animation on frames 0..59)
                var compRect = new RectangleF(22, 948, 576, 108);
                FillRounded(g, brInput, compRect, 14);
                DrawRounded(g, f < 60 ? penActive : penCard, compRect, 14);
                if (f < 60)
                {
                    int chars = Math.Min(fullPrompt.Length, (int)((f + 1) * fullPrompt.Length / 52.0));
                    string typed = fullPrompt.Substring(0, chars) + ((f / 6) % 2 == 0 ? "|" : "");
                    g.DrawString(typed, fChat, brWhite, new RectangleF(38, 962, 544, 82));
                }
                else
                {
                    g.DrawString("Ask Antigravity to refine lighting, materials, or geometry...", fChat, brMuted, new RectangleF(38, 986, 544, 40));
                }

                // Subtle bottom-right FoS branding watermark on final glide
                if (f >= 244)
                {
                    float alpha = Math.Min(1f, (f - 244) / 18f);
                    var wm = new RectangleF(1510, 1002, 386, 52);
                    using (var wb = new SolidBrush(Color.FromArgb((int)(210 * alpha), 15, 23, 42)))
                    using (var wp = new Pen(Color.FromArgb((int)(200 * alpha), 251, 146, 60), 1.6f))
                    using (var wt = new SolidBrush(Color.FromArgb((int)(255 * alpha), 255, 255, 255)))
                    using (var wc = new SolidBrush(Color.FromArgb((int)(255 * alpha), 251, 146, 60)))
                    {
                        FillRounded(g, wb, wm, 12);
                        DrawRounded(g, wp, wm, 12);
                        g.DrawString("FoS Bridge", fBrand, wc, 1528, 1016);
                        g.DrawString("for Blender 4.2–5.3+ & Antigravity", fSmallBold, wt, 1638, 1018);
                    }
                }

                bmp.Save(Path.Combine(outFramesDir, string.Format("frame_{0:D4}.png", f)), ImageFormat.Png);
            }
        }

        stage0.Dispose();
        stage1.Dispose();
        stage2.Dispose();
        stage3.Dispose();
        foreach (var im in glide) im.Dispose();
    }
}
'@

Add-Type -TypeDefinition $code -ReferencedAssemblies System.Drawing

$root = Join-Path (Split-Path -Parent $PSScriptRoot) "store_assets"
Write-Output "Generating 1920x1080 store cover banner..."
[PromoCompositor]::BuildCoverBanner(
    "$root\images\gallery_01_living_room.png",
    "$root\images\gallery_02_steel_structure.png",
    "$root\images\cover_1920x1080.png"
)
Write-Output "Cover banner generated!"

Write-Output "Compositing 312 Full HD video frames (13s @ 24fps)..."
[PromoCompositor]::RenderVideoFrames(
    "$root\_tmp_blender_frames",
    "$root\_tmp_video_frames"
)
Write-Output "All 312 video frames composited!"
