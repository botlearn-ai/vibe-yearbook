// The final page link and the precomputed QR (byte mode, version 3-Q) share this destination.
const courseHome='https://course.botlearn.com.cn/';
// Draw whole pixels, with four white modules of quiet space on every side.
function drawCourseQR(ctx, ink, accent, fieldnotes = false, receipt = null) {
  const rows = [
    '11111110111000100011001111111',
    '10000010001011011000101000001',
    '10111010000100011000101011101',
    '10111010001011100101101011101',
    '10111010110011100101101011101',
    '10000010101110110100101000001',
    '11111110101010101010101111111',
    '00000000010000101011100000000',
    '01111111010111001101000110001',
    '10100100011001000011111111001',
    '10010110100100100110111000000',
    '01101100000000010011111011010',
    '11110010011100011101010100111',
    '00010000000011001001111011001',
    '11110011110011111110101100000',
    '00100001001000110001011011001',
    '11010011110100010100010101101',
    '11100001011010111011111111111',
    '10010010101111100110101110000',
    '10001000001111101001001011001',
    '10110110111000000100111110101',
    '00000000100010001110100011011',
    '11111110111100110101101010000',
    '10000010100100101011100011011',
    '10111010110111000110111111110',
    '10111010111011110011110101000',
    '10111010100110011001111111010',
    '10000010100100001000101011010',
    '11111110011110000111011010100'
  ];
  const unit = receipt ? 6 : 8, margin = 4, size = (rows.length + 2 * margin) * unit;
  // On the receipt, align the edge of the sticker (including the shadow) to the column.
  const x = receipt ? receipt.right - size - 14 : ctx.canvas.width - 107 - size;
  const y = receipt ? receipt.centerY - size / 2 : ctx.canvas.height - 81 - size;
  const box = (x, y, w, h, r, fill, stroke, width) => {
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(x, y, w, h, r);
    else ctx.rect(x, y, w, h);
    if (fill) { ctx.fillStyle = fill; ctx.fill(); }
    if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = width; ctx.stroke(); }
  };
  ctx.save();
  ctx.translate(x,y);
  // A record sleeve sticker or a double rule like the botanical print.
  if (receipt) {
    box(-2,-1,size+16,size+16,21,ink);
    box(-8,-8,size+16,size+16,21,'#fff',ink,4);
  } else {
    if (!fieldnotes) box(-3,-2,size+24,size+24,32,ink);
    box(-12,-12,size+24,size+24,fieldnotes?12:32,'#fff',ink,fieldnotes?3:6);
    if (fieldnotes) box(-3,-3,size+6,size+6,6,null,ink,1.5);
  }
  // Keep the data and finder patterns square even inside the rounded sticker.
  const start = margin*unit;
  ctx.fillStyle = ink;
  rows.forEach((row, i) => {
    for (let j = 0; j < row.length; j++) {
      if (row[j] === '1') ctx.fillRect(start+j*unit, start+i*unit, unit, unit);
    }
  });
  ctx.restore();

  // The Atlas receipt places its own invitation on the same grid as the totals.
  if (receipt) return;
  // Keep the invitation on the paper, outside the QR quiet zone.
  ctx.save();
  ctx.translate(96,ctx.canvas.height-213);
  ctx.textAlign = 'left';
  ctx.textBaseline = 'middle';
  ctx.lineCap = ctx.lineJoin = 'round';
  const face = fieldnotes ? '"Songti SC","Noto Serif SC",serif' : 'Arial,sans-serif';
  ctx.font = 'bold 44px '+face;
  ctx.fillStyle=ink;
  ctx.fillText('做一本自己的',0,0);
  ctx.font='900 66px '+face;
  const title = 'AI 年度回忆录';
  const width = Math.min(362,ctx.measureText(title).width);
  ctx.fillStyle=fieldnotes?'#c5d2ad':'#ffda42';
  ctx.beginPath();
  ctx.moveTo(-7,91);
  ctx.quadraticCurveTo(width*.4,79,width+8,84);
  ctx.lineTo(width+3,110);
  ctx.quadraticCurveTo(width*.6,100,-12,117);
  ctx.fill();
  ctx.fillStyle = ink;
  ctx.fillText(title,0,70,width);
  ctx.strokeStyle=accent;
  ctx.lineWidth=fieldnotes?5:9;
  ctx.beginPath();
  ctx.moveTo(width+36,72);
  ctx.bezierCurveTo(516,98,569,-33,501,-16);
  ctx.bezierCurveTo(438,2,557,103,641,-9);
  ctx.moveTo(594,0);
  ctx.lineTo(642,-13);
  ctx.lineTo(640,33);
  ctx.stroke();
  ctx.restore();
}
