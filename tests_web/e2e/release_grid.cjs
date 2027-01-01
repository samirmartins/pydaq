const assert=require("node:assert/strict");
module.exports=async function verifyReleaseGrid(canvas) {
 const pixels=await canvas.evaluate(c=>{
   const a=c.getContext("2d").getImageData(0,0,c.width,c.height).data;let major=0,minor=0;
   for(let i=0;i<a.length;i+=4){
     if(a[i+3]!==255)continue;
     if(a[i]===191&&a[i+1]===205&&a[i+2]===215)major++;
     if(a[i]===216&&a[i+1]===225&&a[i+2]===231)minor++;
   }
   return {major,minor};
 });
 assert(pixels.major>=200 && pixels.minor>=200,"A desktop plot needs real major and minor grid lines: "+JSON.stringify(pixels));
};
