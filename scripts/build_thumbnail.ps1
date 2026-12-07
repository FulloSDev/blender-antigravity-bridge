$code = @'
using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;

public static class ThumbBuilder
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

    public static void BuildSquareThumb(string livingPath, string outPath)
    {
        using (var living = Image.FromFile(livingPath))
        using (var bmp = new Bitmap(600, 600, PixelFormat.Format32bppArgb))
        using (var g = Graphics.FromImage(bmp))
        {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.InterpolationMode = InterpolationMode.HighQualityBicubic;
            g.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;

            // Center-crop 16:9 living room render focused on TV wall, coffee table & sofa
            Rectangle src = new Rectangle(460, 0, 1080, 1080);
            g.DrawImage(living, new Rectangle(0, 0, 600, 600), src, GraphicsUnit.Pixel);

            // Top + bottom dark slate vignette for ultra-readable product card
            using (var lg = new LinearGradientBrush(
                new Point(0, 0), new Point(0, 600),
                Color.FromArgb(235, 11, 17, 32),
                Color.FromArgb(248, 11, 17, 32)))
            {
                var blend = new ColorBlend(4)
                {
                    Colors = new[] {
                        Color.FromArgb(215, 11, 17, 32),
                        Color.FromArgb(40, 15, 23, 42),
                        Color.FromArgb(160, 15, 23, 42),
                        Color.FromArgb(250, 11, 17, 32)
                    },
                    Positions = new[] { 0.0f, 0.28f, 0.64f, 1.0f }
                };
                lg.InterpolationColors = blend;
                g.FillRectangle(lg, 0, 0, 600, 600);
            }

            // Top pill badge
            var badge = new RectangleF(36, 34, 286, 38);
            using (var p = RoundedRect(badge, 19))
            using (var br = new SolidBrush(Color.FromArgb(180, 15, 23, 42)))
            using (var pen = new Pen(Color.FromArgb(235, 251, 146, 60), 1.8f))
            {
                g.FillPath(br, p);
                g.DrawPath(pen, p);
            }
            using (var f = new Font("Segoe UI", 11.5f, FontStyle.Bold))
            using (var tb = new SolidBrush(Color.FromArgb(255, 253, 186, 116)))
                g.DrawString("BY FoS  •  BLENDER 4.2–5.3+", f, tb, 54, 43);

            // Bottom main title block
            using (var fTitle = new Font("Segoe UI", 42f, FontStyle.Bold))
            using (var fSub = new Font("Segoe UI", 20f, FontStyle.Bold))
            using (var fTag = new Font("Segoe UI", 13f, FontStyle.Regular))
            using (var white = new SolidBrush(Color.White))
            using (var cyan = new SolidBrush(Color.FromArgb(255, 56, 189, 248)))
            using (var muted = new SolidBrush(Color.FromArgb(225, 203, 213, 225)))
            {
                g.DrawString("FoS Bridge", fTitle, white, 34, 382);
                g.DrawString("for Blender & Antigravity / MCP", fSub, cyan, 38, 456);
                g.DrawString("1-Click Setup  •  Zero Dependencies  •  Auto Ctrl+Z", fTag, muted, 38, 502);
            }

            // Bottom-left glowing emerald status chip
            var pill = new RectangleF(38, 542, 230, 32);
            using (var p = RoundedRect(pill, 16))
            using (var br = new SolidBrush(Color.FromArgb(45, 16, 185, 129)))
            using (var pen = new Pen(Color.FromArgb(180, 16, 185, 129), 1.2f))
            using (var gr = new SolidBrush(Color.FromArgb(255, 52, 211, 153)))
            using (var f = new Font("Segoe UI", 10.5f, FontStyle.Bold))
            {
                g.FillPath(br, p);
                g.DrawPath(pen, p);
                g.FillEllipse(gr, 52, 553, 10, 10);
                g.DrawString("Live AI + Viewport Vision", f, gr, 70, 549);
            }

            // Subtle outer border
            using (var pen = new Pen(Color.FromArgb(90, 148, 163, 184), 2f))
                g.DrawRectangle(pen, 1, 1, 598, 598);

            bmp.Save(outPath, ImageFormat.Png);
        }
    }
}
'@

Add-Type -TypeDefinition $code -ReferencedAssemblies System.Drawing
$root = Join-Path (Split-Path -Parent $PSScriptRoot) "store_assets"
[ThumbBuilder]::BuildSquareThumb(
    (Join-Path $root "images\gallery_01_living_room.png"),
    (Join-Path $root "images\thumbnail_600x600.png")
)
Write-Output "Generated thumbnail_600x600.png"
